"""Measure the local Lean checker with one outstanding request at a time."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import threading
from time import perf_counter_ns

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from fixtures.soleana.blocks import verify

LEAN = verify.LEAN
CHECK = [*verify.CHECK, "--timings"]
AGAVE = json.loads((Path(__file__).parent / "agave/reference.json").read_bytes())["agave"]
METRICS = ("prepare_ns", "kernel_ns", "checker_ns", "round_trip_ns")


def command(*args):
    return subprocess.check_output(args, cwd=LEAN, text=True, timeout=30).strip()


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


def machine():
    cpu = platform.processor()
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    elif sys.platform == "linux":
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.partition(":")[2].strip()
                break
    memory = psutil.virtual_memory()
    disk = shutil.disk_usage(LEAN)
    limits = {}
    for name in ("cpu.max", "memory.max"):
        path = Path("/sys/fs/cgroup") / name
        if path.is_file():
            limits[name] = path.read_text().strip()
    return dict(os=platform.system(), release=platform.release(), arch=platform.machine(),
                cpu=cpu, cores=psutil.cpu_count(logical=False), logical_cpus=psutil.cpu_count(),
                memory_bytes=memory.total, available_bytes=memory.available,
                disk_bytes=disk.total, free_disk_bytes=disk.free, cgroup_v2=limits)


def resources(process):
    cpu = process.cpu_times()
    memory = process.memory_info()
    stats = dict(user_s=cpu.user, system_s=cpu.system, rss_bytes=memory.rss)
    if hasattr(process, "cpu_affinity"):
        stats["allowed_cpus"] = len(process.cpu_affinity())
    if hasattr(memory, "peak_wset"):
        stats["peak_rss_bytes"] = memory.peak_wset
    if hasattr(process, "io_counters"):
        io = process.io_counters()
        stats.update(read_bytes=io.read_bytes, write_bytes=io.write_bytes)
    disk = psutil.disk_io_counters()
    if disk:
        stats.update(host_disk_read_bytes=disk.read_bytes, host_disk_write_bytes=disk.write_bytes)
    return stats


def summary(values):
    ordered = sorted(v for v in values if v is not None)
    count = len(ordered)
    result = {"count": count}
    if count:
        result["max"] = ordered[-1]
    for label, rank, minimum in (("p50", 500, 1), ("p99", 990, 100), ("p999", 999, 1000)):
        if count >= minimum:
            result[label] = ordered[(rank * count - 1) // 1000]
    return result


def parse(line, expected):
    match = re.fullmatch(rb"(accept|reject) ([0-9]+) ([0-9]+) ([0-9]+|skipped)\r?\n", line)
    if not match or match[1].decode() != expected:
        raise ValueError(f"expected {expected}, received {line!r}")
    total, prepare = int(match[2]), int(match[3])
    kernel = None if match[4] == b"skipped" else int(match[4])
    if prepare > total or (kernel is None and expected == "accept") or (
            kernel is not None and prepare + kernel != total):
        raise ValueError(f"inconsistent timings: {line!r}")
    return prepare, kernel, total


def measure(proc, inputs, report, writer):
    samples = {case["name"]: [] for case in report["cases"]}
    for iteration in range(-report["warmup"], report["rounds"]):
        for i, request in enumerate(inputs):
            case = report["cases"][i]
            start = perf_counter_ns()
            proc.stdin.write(request)
            proc.stdin.flush()
            line = proc.stdout.readline(128)
            elapsed = perf_counter_ns() - start
            try:
                timings = (*parse(line, case["expected"]), elapsed)
            except ValueError as error:
                raise ValueError(f"round {iteration}, {case['name']}: {error}") from error
            writer.writerow((iteration, case["name"], case["expected"], *timings))
            if iteration >= 0:
                samples[case["name"]].append(timings)
    return samples


def run_checker(out, inputs, report):
    # Launch Lean directly so RSS, CPU time and readiness belong to the checker.
    prefix = Path(command("lean", "--print-prefix"))
    libraries = [LEAN / ".lake/build/lib/lean", prefix / "lib/lean"]
    env = dict(os.environ, LEAN_SYSROOT=str(prefix), LEAN_PATH=os.pathsep.join(map(str, libraries)))
    program = prefix / "bin" / ("lean.exe" if os.name == "nt" else "lean")
    with (out / "samples.csv").open("w", newline="", encoding="utf-8") as raw:
        writer = csv.writer(raw)
        writer.writerow(("round", "case", "verdict", *METRICS))
        start = perf_counter_ns()
        with subprocess.Popen([str(program), *CHECK[1:]], cwd=LEAN, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            deadline = threading.Timer(300, proc.kill)
            deadline.start()
            try:
                ready = proc.stdout.readline(128)
                report["startup_ns"] = perf_counter_ns() - start
                if ready.rstrip(b"\r\n") != b"ready":
                    raise RuntimeError(f"checker failed to start: {ready!r}")
                process = psutil.Process(proc.pid)
                report["ready"] = resources(process)
                samples = measure(proc, inputs, report, writer)
                report["finished"] = resources(process)
                proc.stdin.close()
                if proc.stdout.readline(128) or proc.wait(timeout=10):
                    raise RuntimeError("unexpected output or nonzero checker exit")
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    proc.kill()
    return {name: {metric: summary(column) for metric, column in zip(METRICS, zip(*rows))}
            for name, rows in samples.items()}


def write_report(out, report):
    path = out / "run.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=1000)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.rounds < 1 or args.warmup < 0:
        parser.error("rounds must be positive and warmup must be nonnegative")
    now = datetime.now(timezone.utc)
    out = args.out or LEAN / "out" / now.strftime("%Y%m%dT%H%M%S.%fZ")
    out.mkdir(parents=True, exist_ok=False)
    print("Output:", out, flush=True)
    os.environ["LEAN_NUM_THREADS"] = "2"
    report = dict(status="incomplete", started_utc=now.isoformat(), rounds=args.rounds,
                  warmup=args.warmup, lean_threads=2, cases=[])
    write_report(out, report)
    try:
        report.update(commit=command("git", "rev-parse", "HEAD"),
                      dirty=bool(command("git", "status", "--porcelain")),
                      agave_base=AGAVE, machine=machine(), python=platform.python_version(),
                      psutil=psutil.__version__, lake=command("lake", "--version"),
                      toolchain=(LEAN / "lean-toolchain").read_text().strip(),
                      commands_in_lean=[verify.BUILD, verify.AXIOMS, CHECK],
                      reproduce=["python", "benchmarks/soleana/run.py", "--rounds",
                                 str(args.rounds), "--warmup", str(args.warmup)])
        inputs = []
        for name, expected, claim, proof in verify.cases():
            payload = encode(dict(claim=claim, proof=proof))
            report["cases"].append(dict(name=name, expected=expected, request_bytes=len(payload),
                                        proof_bytes=len(encode(proof))))
            inputs.append(payload + b"\n")
        if not inputs or len(set(c["name"] for c in report["cases"])) != len(inputs):
            raise ValueError("empty or duplicate fixtures")
        data = b"".join(inputs)
        (out / "requests.jsonl").write_bytes(data)
        report["requests_sha256"] = hashlib.sha256(data).hexdigest()
        report["lean"] = verify.prepare()
        artifact = LEAN / ".lake/build/lib/lean/Soleana.olean"
        report["model_sha256"] = hashlib.sha256(artifact.read_bytes()).hexdigest()
        write_report(out, report)
        report["summary"] = run_checker(out, inputs, report)
        report["status"] = "passed"
    except (Exception, SystemExit) as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        write_report(out, report)
    print(f"Startup {report['startup_ns'] / 1e6:.1f} ms")
    for name, stats in report["summary"].items():
        print(f"{name:32} checker p50 {stats['checker_ns']['p50'] / 1000:9.1f} us")


if __name__ == "__main__":
    main()
