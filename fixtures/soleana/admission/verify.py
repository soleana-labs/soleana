"""Check every candidate with a fresh worker and with a reused, immutable Lean environment."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from select import select
import subprocess
import sys
from time import perf_counter_ns

from codec import HEADER, MESSAGE, TIP, Request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def prepare():
    for line in (HERE/"sources.sha256").read_text().splitlines():
        digest, name = line.split()
        if sha256((ROOT/name).read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"source changed: {name}")
    lean = ROOT/"lean"
    version = subprocess.check_output(["lean", "--version"], cwd=lean, text=True).strip()
    if "611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9" not in version:
        raise RuntimeError("unexpected kernel")
    prefix = subprocess.check_output(["lean", "--print-prefix"], cwd=lean, text=True).strip()
    os.environ["SOLEANA_LEAN_PREFIX"] = prefix
    subprocess.run(["lake", "build", "--wfail", "soleana-admission"], cwd=lean, check=True)
    return version


def compare(name, case, result, elapsed):
    if not case["expected"].items() <= result.items():
        raise AssertionError(f"{name}: expected {case['expected']}, received {result}")
    result.update(wall_ns=elapsed, remaining_ns=200_000_000-elapsed)
    return result


def fresh(cases, command):
    tips = set()
    for name, case in cases.items():
        data = bytes.fromhex(case["request_hex"])
        accepted = case["expected"]["verdict"] == "accept"
        if accepted and data[0] and data[1:1+TIP.size] not in tips:
            raise AssertionError(f"{name}: unknown parent")
        start = perf_counter_ns()
        proc = subprocess.run(command, input=data, stdout=subprocess.PIPE, timeout=35)
        result = compare(name, case, json.loads(proc.stdout), perf_counter_ns()-start)
        if proc.returncode != int(not accepted):
            raise AssertionError(f"{name}: checker exit {proc.returncode}")
        case["cold"] = result
        if accepted:
            tips.add(TIP.pack(result["slot"], bytes.fromhex(result["block"]),
                              bytes.fromhex(result["root"])))
    return len(tips)


def resident(cases, command, repeat):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            for i in range(repeat):
                for name, case in cases.items():
                    data = bytes.fromhex(case["request_hex"])
                    start = perf_counter_ns()
                    process.stdin.write(len(data).to_bytes(4, "big") + data)
                    process.stdin.flush()
                    if not select([process.stdout], [], [], 35)[0]:
                        raise TimeoutError(name)
                    result = json.loads(process.stdout.readline())
                    elapsed = perf_counter_ns()-start
                    case.setdefault("series", []).append(compare(name, case, result, elapsed))
            process.stdin.close()
            if process.wait(timeout=5) != 0:
                raise AssertionError("worker failed")
        finally:
            if process.poll() is None:
                process.kill()


def run(report, system, repeat, output, version):
    options = ["--system-sandbox"] if system else []
    command = ["sh", HERE/"check.sh"]
    cases = report["cases"]
    accepted = fresh(cases, command + options)
    resident(cases, command + ["--batch"] + options, repeat)
    for name in ("deploy-first", "deploy-second"):
        data = bytes.fromhex(cases[name]["request_hex"])
        msg = Request(*MESSAGE.unpack_from(data, 1 + TIP.size + 4 + HEADER.size))
        print(f"{name} {msg.source.hex()}")
    first = next(iter(cases.values()))["series"][0]
    warm = [s for c in cases.values() for s in c["series"] if s is not first]
    worst = max(s["wall_ns"] for s in warm)
    peak = max(s.get("kernel_peak_kib", 0) for s in warm)
    largest = max(c["cold"].get("proof_bytes", 0) for c in cases.values())
    print(f"PASS  {accepted} accepted, {len(cases)-accepted} rejected, "
          f"{len(cases)*(repeat+1)} checks, largest proof {largest} bytes")
    print(f"Resident worker after startup: max {worst/1e6:.2f} ms, "
          f"minimum slot time left {(200_000_000-worst)/1e6:.2f} ms, peak kernel {peak} KiB")
    if output:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        report.update(commit=commit, lean=version, platform=platform.platform(),
                      cpus=os.cpu_count(), python=platform.python_version())
        output.write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system-sandbox", action="store_true")
    parser.add_argument("--out", type=Path, help="save replay inputs and measurements")
    parser.add_argument("--programs", type=Path, nargs=2, metavar=("FIRST", "SECOND"),
                        help="deploy two local Lean vaults with a fresh key")
    parser.add_argument("--repeat", type=int, default=2, help="passes in the resident worker")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    version = prepare()
    files = [p.resolve() for p in args.programs or []]
    report = json.loads(subprocess.check_output([sys.executable, "-B", HERE/"cases.py", *files], cwd=ROOT))
    if not files:
        for line in (HERE/"vectors.sha256").read_text().splitlines():
            expected, name = line.split()
            data = bytes.fromhex(report["cases"][name]["request_hex"])
            if sha256(data).hexdigest() != expected:
                raise AssertionError(f"changed reference packet: {name}")
    run(report, args.system_sandbox, args.repeat, args.out, version)


if __name__ == "__main__":
    main()
