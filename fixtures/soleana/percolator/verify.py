"""Build the narrow Percolator fixture and verify its saved results. Requires Git, Lake and Python 3.9+."""
import csv
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PINS = {
    "percolator-lean": "a6c7e9d12f5b183a3a4e83139a90475af8ca1416",
    "lean-svm": "8393f43f591e5caf7a0b4e68725d0d231bc7bc44",
}
PRICE_HASH = "ca20e06c2e80a543ad65ff37d96f32a88b76ebbe240d38cbb475c5c4fb901f70"
SOURCE = "Percolator/Core/Impl/NewPrice.lean"


def run(*args, capture=False):
    return subprocess.run(args, cwd=ROOT, check=True, encoding="utf-8",
                          stdout=subprocess.PIPE if capture else None).stdout


def prepare_price(package):
    # This is the pure calculation from Op 4. Skip the account macro, decoder,
    # handler and other imports. Validate the entire source before slicing it.
    text = (package / SOURCE).read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != PRICE_HASH:
        raise ValueError("Unexpected NewPrice.lean source")
    body = text[text.index("structure Seen where"):text.index("open Oracle in")]
    preamble = f"""-- Extracted by verify.py from aeyakovenko/percolator-lean, Apache-2.0.
-- {PINS["percolator-lean"]} / {SOURCE}
-- Only the calculation. The namespace and imports have changed.
import Percolator.Core.Impl.Funding
set_option autoImplicit false
namespace Soleana.Oracle
open LeanSVM LeanSVM.Verify LeanSVM.Verify.Query LeanSVM.Verify.DslArith
open Percolator Percolator.Core.Impl
"""
    out = ROOT / "Soleana" / "Oracle.lean"
    contents = preamble + body + "end Soleana.Oracle\n"
    if not out.exists() or out.read_text(encoding="utf-8") != contents:
        out.write_text(contents, encoding="utf-8")


def main():
    os.environ.setdefault("LEAN_NUM_THREADS", "2")
    packages = ROOT / ".lake" / "packages"
    if not (ROOT / "lake-manifest.json").exists() or any(
            not (packages / name / ".git").exists() for name in PINS):
        run("lake", "update")
    for name, pin in PINS.items():
        path = str(packages / name)
        rev = run("git", "-C", path, "rev-parse", "HEAD", capture=True).strip()
        if rev != pin:
            raise ValueError(f"{name} expected {pin}, got {rev}")
        run("git", "-C", path, "diff", "--quiet", "HEAD", "--", ".")
    prepare_price(packages / "percolator-lean")
    run("lake", "build", "--wfail", "Soleana")
    run("lake", "env", "lean", "-s", "65536", "-DwarningAsError=true", "Check.lean")
    results = run("lake", "env", "lean", "--run", "Main.lean", capture=True)
    rows = list(csv.reader(io.StringIO(results)))
    if len(rows) != 21:
        raise ValueError("Expected a header and 20 results")
    with (ROOT / "results.csv").open(encoding="utf-8", newline="") as saved:
        if rows != list(csv.reader(saved)):
            raise ValueError("Replay differs from results.csv")
    print("PASS  all 20 rows match results.csv")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as err:
        if err.stdout:
            print(err.stdout, file=sys.stderr)
        raise
