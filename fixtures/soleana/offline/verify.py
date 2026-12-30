"""Verify each saved request in a new offline process after the producer has exited."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from wire import ANCHOR

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def prepare():
    for entry in (HERE / "sources.sha256").read_text().splitlines():
        digest, path = entry.split()
        if sha256((ROOT / path).read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"unexpected input {path}")
    lean = ROOT / "lean"
    version = subprocess.check_output(["lean", "--version"], cwd=lean, text=True).strip()
    if "611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9" not in version:
        raise RuntimeError("unexpected Lean kernel")
    prefix = subprocess.check_output(["lean", "--print-prefix"], cwd=lean, text=True).strip()
    os.environ["SOLEANA_LEAN_PREFIX"] = prefix
    subprocess.run(["lake", "build", "--wfail", "soleana-offline"], cwd=lean, check=True)
    return version


def check(command, frame, expected, name):
    start = perf_counter_ns()
    proc = subprocess.run(command, input=frame, stdout=subprocess.PIPE, timeout=45)
    elapsed = perf_counter_ns() - start
    result = json.loads(proc.stdout)
    if proc.returncode != int(expected["verdict"] == "reject") or not expected.items() <= result.items():
        raise AssertionError(f"{name}: {result}, expected {expected}")
    result["wall_ns"] = elapsed
    return result


def run(command, directory, repeat):
    index = json.loads(subprocess.check_output(
        [sys.executable, "-B", HERE / "cases.py", directory], cwd=ROOT))
    verified = set()
    rejected = 0
    for name, case in index.items():
        frame = (directory / f"{name}.bin").read_bytes()
        case["request_hex"] = frame.hex()
        expected = case.pop("expected")
        valid = expected["verdict"] == "accept"
        if valid and frame[0] and frame[1:1+ANCHOR.size] not in verified:
            raise AssertionError(f"{name}: parent never verified")
        samples = [check(command, frame, expected, name) for _ in range(repeat if valid else 1)]
        case["checks"] = samples
        first = samples[0]
        if valid:
            tip = ANCHOR.pack(first["slot"], bytes.fromhex(first["block"]), bytes.fromhex(first["root"]))
            if tip in verified:
                raise AssertionError(f"{name}: repeated block")
            verified.add(tip)
            print(f"{name:25} {case['producer']['packet_bytes']:4} B  "
                  f"term {first['proof_bytes']:4} B  {first['proof_nodes']:4} nodes  "
                  f"kernel {first['kernel_ns']/1e6:6.2f} ms  wall {first['wall_ns']/1e6:6.2f} ms")
        else:
            rejected += 1
    total = sum(len(c["checks"]) for c in index.values())
    print(f"PASS  {len(verified)} distinct blocks, {rejected} rejected, {total} checks")
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system-sandbox", action="store_true", help="use sudo for Bubblewrap")
    parser.add_argument("--out", type=Path, help="write JSON including exact request bytes")
    parser.add_argument("--repeat", type=int, default=1, help="fresh checks per accepted packet")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    version = prepare()
    command = ["sh", HERE / "check.sh"]
    if args.system_sandbox:
        command.append("--system-sandbox")
    with TemporaryDirectory() as folder:
        cases = run(command, Path(folder), args.repeat)
    if args.out:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        report = dict(commit=commit, lean=version, platform=platform.platform(),
                      python=platform.python_version(), cpus=os.cpu_count(), cases=cases)
        args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
