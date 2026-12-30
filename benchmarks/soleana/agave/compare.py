"""Build the pinned Agave validator and Soleana, then replay one bank workload."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from time import perf_counter_ns
import tomllib

ROOT = Path(__file__).resolve().parents[3]
REFERENCE = json.loads(Path(__file__).with_name("reference.json").read_bytes())
TEST = Path("runtime/tests/soleana_slots.rs")
BUILD = ["cargo", "build", "--locked", "--profile", "dev",
         "-p", "agave-validator", "--bin", "agave-validator"]
COMPILE_TEST = ["cargo", "test", "--locked", "-p", "solana-runtime",
                "--test", TEST.stem, "--features", "agave-unstable-api,dev-context-only-utils",
                "--no-run"]


def output(*cmd, cwd=ROOT):
    return subprocess.check_output(cmd, cwd=cwd, text=True).strip()


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def address_bits(cpuinfo):
    # Some hypervisors return zero to jemalloc's CPU probe even when Linux reports the width.
    match = re.search(r"^address sizes\s*:.*,\s*(\d+) bits virtual", cpuinfo, re.MULTILINE)
    if not match or match[1] not in ("48", "57"):
        raise ValueError("unknown x86-64 virtual address width")
    return match[1]


def check_inputs(source):
    def manifest(path):
        return tomllib.loads((source / path).read_text(encoding="utf-8"))

    for path, expected in REFERENCE["sha256"].items():
        if digest(source / path) != expected:
            raise ValueError(f"{path} differs from the Agave reference")
    if manifest("rust-toolchain.toml")["toolchain"]["channel"] != REFERENCE["rust"]:
        raise ValueError("Rust toolchain changed")
    if manifest("Cargo.toml")["workspace"]["package"]["version"] != REFERENCE["version"]:
        raise ValueError("Agave version changed")
    for directory, package in [("runtime", "solana-runtime"), ("validator", "agave-validator")]:
        if manifest(f"{directory}/Cargo.toml")["package"]["name"] != package:
            raise ValueError(f"unexpected package in {directory}")


def machine(out):
    mem = Path("/proc/meminfo").read_text().splitlines()
    limits = {}
    for key in ("cpu.max", "memory.max", "memory.swap.max"):
        path = Path("/sys/fs/cgroup") / key
        if path.exists():
            limits[key] = path.read_text().strip()
    return {
        "platform": platform.platform(), "cpu": json.loads(output("lscpu", "--json")),
        "available_cpus": sorted(os.sched_getaffinity(0)), "cgroup": limits,
        "memory_kib": {k[:-1]: int(v) for k, v, *_ in map(str.split, mem)
                       if k in ("MemTotal:", "MemAvailable:", "SwapTotal:")},
        "disk_bytes": shutil.disk_usage(out)._asdict(),
        "tools": {cmd: output(cmd, flag) for cmd, flag in [
            ("rustc", "-Vv"), ("cargo", "-V"), ("clang", "--version"),
            ("clang++", "--version"), ("protoc", "--version"), ("ld", "--version")
        ]},
    }


def run(directory, env, name, command):
    log = directory / f"{name}.log"
    print(f"{directory.name}   {' '.join(command)}", flush=True)
    start = perf_counter_ns()
    with log.open("wb") as stream:
        result = subprocess.run(command, env=env, cwd=directory / "src",
                                stdout=stream, stderr=subprocess.STDOUT)
    entry = dict(argv=command, elapsed_ns=perf_counter_ns() - start, exit=result.returncode)
    with (directory / "commands.jsonl").open("a") as stream:
        print(json.dumps(entry), file=stream)
    if result.returncode:
        raise RuntimeError(f"{name} failed, see {log}")
    return log


def version_id(version, revision):
    expected = f"agave-validator {REFERENCE['version']} (src:{revision[:8]}; feat:"
    if not version.startswith(expected) or not re.fullmatch(
        r"[0-9a-f]{8}, client:Agave\)", version[len(expected):]
    ):
        raise ValueError(f"unexpected validator identity {version!r}")
    return version[len(expected):][:8]


def parse_result(text):
    rows = re.findall(r"SOLEANA (\{.*\})", text)
    if len(rows) != 1:
        raise ValueError("expected one completed replay")
    result = json.loads(rows[0])
    if result["genesis"] != REFERENCE["genesis"]:
        raise ValueError("unexpected reference genesis")
    if len(result["banks"]) != 34 or not all(
        re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", value)
        for value in result["banks"]
    ):
        raise ValueError("missing or invalid genesis or bank hashes")
    return result


def build(directory, revision, flags, workload):
    source = directory / "src"
    source.mkdir(parents=True)
    with subprocess.Popen(["git", "archive", revision], cwd=ROOT, stdout=subprocess.PIPE) as git:
        subprocess.run(["tar", "-xf", "-", "-C", source], stdin=git.stdout, check=True)
        if git.wait():
            raise RuntimeError(f"could not export {revision}")
    check_inputs(source)
    env = {k: os.environ[k] for k in ("HOME", "PATH", "CARGO_HOME", "RUSTUP_HOME") if k in os.environ}
    env.update(flags, CI_COMMIT=revision, CARGO_TARGET_DIR=str(directory / "target"))
    run(directory, env, "build", BUILD)
    debug = directory / "target/debug"
    validator = debug / "agave-validator"
    version = run(directory, env, "version", [str(validator), "--version"]).read_text().strip()
    feature_set = version_id(version, revision)

    # Compile the identical test only after building the unmodified validator.
    (source / TEST).write_bytes(workload)
    run(directory, env, "compile-test", COMPILE_TEST)
    test, = [p for p in (debug / "deps").glob(f"{TEST.stem}-*") if os.access(p, os.X_OK)]
    log = run(directory, env, "replay", [str(test), "--nocapture", "--test-threads=1"])
    result = dict(revision=revision, version=version, feature_set=feature_set,
                  validator_sha256=digest(validator), replay=parse_result(log.read_text()))
    (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def compare(agave, soleana):
    for field in ("feature_set", "replay"):
        if agave[field] != soleana[field]:
            raise ValueError(f"{field} differs between Agave and Soleana")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory outside the checkout")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--rocksdb", type=Path, help="reuse a local librocksdb.a from the pinned build")
    args = parser.parse_args()
    out = args.output.resolve()
    if sys.platform != "linux" or platform.machine() != "x86_64":
        parser.error("use Linux x86-64")
    if args.jobs < 1 or out.is_relative_to(ROOT):
        parser.error("use a positive job count and an output directory outside the checkout")
    if output("git", "status", "--porcelain"):
        parser.error("start from a clean checkout")
    head = output("git", "rev-parse", "HEAD")
    base = REFERENCE["agave"]
    subprocess.run(["git", "merge-base", "--is-ancestor", base, head], cwd=ROOT, check=True)
    check_inputs(ROOT)
    flags = dict(CC="clang", CXX="clang++", PROTOC=shutil.which("protoc"),
                 JEMALLOC_SYS_WITH_LG_VADDR=address_bits(Path("/proc/cpuinfo").read_text()),
                 CARGO_BUILD_JOBS=str(args.jobs), CARGO_PROFILE_DEV_DEBUG="0",
                 CARGO_INCREMENTAL="0", CARGO_NET_GIT_FETCH_WITH_CLI="true", RAYON_NUM_THREADS="2")
    if args.rocksdb:
        library = args.rocksdb.resolve(strict=True)
        if library.name != "librocksdb.a" or not library.is_file():
            parser.error("expected a static librocksdb.a")
        # A prebuilt archive skips the build script that normally links the C++ runtime.
        config = tomllib.loads((ROOT / ".cargo/config.toml").read_text())
        rustflags = config["target"]["x86_64-unknown-linux-gnu"]["rustflags"]
        flags.update(ROCKSDB_LIB_DIR=str(library.parent), ROCKSDB_STATIC="1",
                     RUSTFLAGS=" ".join([*rustflags, "-Clink-arg=-lstdc++"]))
    out.mkdir(parents=True)
    host = machine(out)
    for tool in ("cargo", "rustc"):
        if host["tools"][tool].split()[1] != REFERENCE["rust"]:
            parser.error(f"wrong {tool} version")
    workload = (ROOT / TEST).read_bytes()
    inputs = dict(reference=REFERENCE, soleana=head, machine=host, flags=flags,
                  workload_sha256=hashlib.sha256(workload).hexdigest())
    if args.rocksdb:
        inputs["rocksdb_sha256"] = digest(library)
    (out / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n")
    agave = build(out / "agave", base, flags, workload)
    soleana = build(out / "soleana", head, flags, workload)
    if args.rocksdb and digest(library) != inputs["rocksdb_sha256"]:
        raise ValueError("RocksDB changed during the comparison")
    compare(agave, soleana)
    print(f"Feature set, genesis and all 34 bank hashes match. Results in {out}")


if __name__ == "__main__":
    main()
