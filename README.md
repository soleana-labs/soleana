# Soleana

A Lean-first Solana fork exploring whether validators can check a proof of every block before voting.

![Three linked blocks on the Soleana network](docs/soleana/banner.png)

## Current scope

The local model checks transfers, failures and fee accounting. A separate Percolator fixture tests the distribution of collateral after a trade. The Agave validator in this tree does not yet enforce these proofs. There is no public testnet or measured network throughput.

## Check the transfer model

Install [Lean with elan](https://lean-lang.org/install/) and Python 3.9 or newer. From the repository root, run

```sh
python fixtures/soleana/blocks/verify.py
```

The [tests](fixtures/soleana/blocks/verify.py) build the [model](lean/Soleana.lean) with the [pinned toolchain](lean/lean-toolchain), check its [axiom dependencies](lean/CheckAxioms.lean) and send valid and invalid blocks to the [Lean kernel checker](lean/Check.lean). They include the transfer from section 6 of the Soleana whitepaper. A payout that preserves the total but credits the wrong amount must fail.

The model proves balance conservation, one receipt per transaction and one fee per step. It checks each example independently. The caller supplies the starting balances and a numeric binding. The checker does not yet authenticate signatures, derive the binding from block bytes or verify a parent state commitment.

## Measure the local checker

From the repository root, with a Python virtual environment active, run

```sh
python -m pip install -r benchmarks/soleana/requirements.txt
python benchmarks/soleana/run.py
```

The [benchmark](benchmarks/soleana/README.md) separates process startup, proof preparation and kernel checks. Each run saves the inputs, per-request timings and machine details under `lean/out/`. These measurements cover a single local process. Validator execution, voting and network traffic remain unmeasured.

## Compare the runtime with Agave

On Linux x86-64, follow the [local build guide](docs/soleana/agave-comparison.md) and run from a clean checkout

```sh
python3 benchmarks/soleana/agave/compare.py ../soleana-comparison
```

The comparison builds both validators and replays the same transfers through each runtime. It checks the 200 ms slot setting from genesis, the first change in resource limits and recovery from two snapshots. This is a local test configuration. It does not change validator defaults.

## Replay a perpetual trade

From the repository root, with Python 3.9 or newer and Git installed, run

```sh
python fixtures/soleana/percolator/verify.py
```

The first run fetches pinned revisions of [Percolator Lean](https://github.com/aeyakovenko/percolator-lean) and [lean-svm](https://github.com/aeyakovenko/lean-svm). The [20 reference cases](fixtures/soleana/percolator/results.csv) cover four position sizes and five closing prices. A separate check rejects a one-millionth shift in payout even when the total is unchanged.

## Lineage

Soleana starts at [Agave v4.5.2](https://github.com/anza-xyz/agave/tree/cc3309b573fc46ea7e5beece3bcfb2b455cf3599). The [upstream build guide](AGAVE.md) describes Agave. Inherited publishing jobs are inactive in this fork. See [LICENSE](LICENSE) and the [Percolator license](fixtures/soleana/percolator/UPSTREAM-LICENSE.txt).
