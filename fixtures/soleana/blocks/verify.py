"""Run the local block fixtures through the same checker process."""

import json
from pathlib import Path
import re
import subprocess
import sys

LEAN = Path(__file__).resolve().parents[3] / "lean"


def cases():
    initial = [1_000_000, 0, 0, 0]
    genesis = dict(binding=0, parent=0, slot=0, pre=initial, txs=[], post=initial, codes=[])
    start = dict(rule=0, binding=0, steps=[])
    yield "genesis", "accept", genesis, start
    yield "changed genesis supply", "reject", dict(genesis, post=[999_999, 0, 0, 0]), start

    empty = dict(genesis, binding=1, slot=1)
    stop = dict(rule=1, binding=1, steps=[])
    yield "empty successor", "accept", empty, stop
    yield "skipped slot", "reject", dict(empty, slot=2), stop
    yield "unknown proof rule", "reject", empty, dict(stop, rule=2)

    # Section 6 uses a separate ledger. State order is faucet, Alice, Bob, fees.
    before = [0, 100, 25, 5]
    paid = [0, 59, 65, 6]
    charged = [0, 58, 65, 7]
    send = [1, 2, 40]
    overdraft = [1, 2, 80]
    transfer = dict(binding=11, parent=10, slot=11, pre=before, txs=[send], post=paid, codes=[0])
    proof = dict(rule=1, binding=11, steps=[[0, *paid]])
    yield "transfer", "accept", transfer, proof
    yield "changed recipient", "reject", dict(transfer, txs=[[1, 0, 40]]), proof
    yield "missing step", "reject", transfer, dict(proof, steps=[])
    yield "wrong binding", "reject", transfer, dict(proof, binding=12)
    yield "wrong receipt", "reject", dict(transfer, codes=[1]), proof

    # Change the claim and evidence together so only execution exposes the error.
    shifted = [0, 60, 64, 6]
    yield ("balanced mispayment", "reject", dict(transfer, post=shifted),
           dict(proof, steps=[[0, *shifted]]))

    failed = dict(binding=12, parent=11, slot=12, pre=paid, txs=[overdraft], post=charged, codes=[1])
    failure = dict(rule=1, binding=12, steps=[[1, *charged]])
    yield "failed transfer pays one fee", "accept", failed, failure
    yield ("waived failure fee", "reject", dict(failed, post=paid),
           dict(failure, steps=[[1, *paid]]))

    pair = dict(transfer, txs=[send, overdraft], post=charged, codes=[0, 1])
    both = dict(proof, steps=[[0, *paid], [1, *charged]])
    yield "ordered transfers", "accept", pair, both
    yield "reversed transactions", "reject", dict(pair, txs=[overdraft, send]), both

    for count, expected in [(8, "accept"), (9, "reject")]:
        steps = [[0, 1_000_000 - 2 * i, i, 0, i] for i in range(1, count + 1)]
        block = dict(empty, txs=[[0, 1, 1]] * count, post=steps[-1][1:], codes=[0] * count)
        yield f"{count} transactions", expected, block, dict(stop, steps=steps)


def main():
    pin = (LEAN / "lean-toolchain").read_text(encoding="utf-8").strip()
    version = subprocess.check_output(["lean", "--version"], cwd=LEAN, text=True, timeout=120)
    if not version.startswith(f"Lean (version {pin.split(':v')[-1]},"):
        sys.exit(f"Expected {pin}, found {version.strip()}")

    subprocess.run(["lake", "build", "--wfail"], cwd=LEAN, check=True, timeout=120)
    lean = ["lake", "env", "lean", "-DwarningAsError=true"]
    subprocess.run([*lean, "CheckAxioms.lean"], cwd=LEAN, check=True, timeout=60)
    tests = list(cases())
    requests = "".join(json.dumps({"claim": claim, "proof": proof}) + "\n"
                       for _, _, claim, proof in tests)
    output = subprocess.run([*lean, "--run", "Check.lean"], cwd=LEAN, check=True,
                            input=requests, text=True, stdout=subprocess.PIPE, timeout=60)
    lines = output.stdout.splitlines()
    if not tests or lines[:1] != ["ready"] or len(lines) != len(tests) + 1:
        sys.exit(f"Expected ready and {len(tests)} verdicts, got {lines!r}")
    for (name, expected, _, _), line in zip(tests, lines[1:]):
        if not re.fullmatch(rf"{expected} [0-9]+", line):
            sys.exit(f"{name}: expected {expected}, got {line!r}")
    print(f"PASS  {len(tests)} block verdicts matched")


if __name__ == "__main__":
    main()
