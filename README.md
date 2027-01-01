# Soleana

A Lean-first Solana fork exploring whether validators can check a proof of every block before voting.

![Three linked blocks on the Soleana network](docs/soleana/banner.png)

## Current scope

The [program admission experiment](fixtures/soleana/admission/README.md) lets a fresh key deploy two immutable Lean vaults on a local ledger. The kernel checks the exact bytecode, financial safety proofs and each block. The supported program language covers deposits, withdrawals and voluntary migration.

The [offline experiment](fixtures/soleana/offline/README.md) checks proof-carrying blocks from a fixed genesis. Each new verifier needs a 72-byte parent commitment and the next block. A Python reader checks signatures and account proofs. Lean's kernel checks the exact execution theorem, including fees and receipts.

The [delegation model](docs/soleana/protocol.md) tests voting weights separately with complete state openings. The Agave validator does not yet enforce these proofs. There is no public testnet or measured network throughput.

## Verify a block offline

Use Ubuntu 24.04, [Lean](lean/lean-toolchain), Python 3.12, a virtual environment and Bubblewrap. From a clean checkout, run

```sh
python3.12 -m venv lean/.venv
. lean/.venv/bin/activate
python -m pip install -r fixtures/soleana/protocol/requirements.txt
python -B fixtures/soleana/offline/verify.py
```

The producer exits before verification starts. Each candidate runs in a new network namespace without a ledger. The [replay guide](fixtures/soleana/offline/README.md) covers restricted hosts, inspecting one packet and measuring both proof forms.

## Deploy two Lean vaults locally

With the environment above active, run

```sh
dir=fixtures/soleana/admission
python -B "$dir/verify.py" --programs "$dir/First.lean" "$dir/Second.lean"
python -B fixtures/soleana/admission/verify.py
```

The first command funds a new developer, prints both program IDs and checks two users' exits. The second tests the [admission rules](fixtures/soleana/admission/README.md), including attempts to replace code, reuse a certificate and move a claim without consent. On hosts with restricted user namespaces, add `--system-sandbox` to both commands after reviewing the [sandbox](fixtures/soleana/admission/check.sh).

## Check the block statement

In the same environment, run

```sh
python -B fixtures/soleana/protocol/verify.py
```

If the host restricts unprivileged namespaces, follow the [sandbox instructions](docs/soleana/protocol.md#run-the-checks). The test uses a fixed allocation and complete state openings. It checks the [whitepaper](https://soleanalabs.com/whitepaper) transfer, altered proofs and two ledgers across two epoch changes. The test keys are public.

## Check the smaller transfer model

Install [Lean with elan](https://lean-lang.org/install/) and Python 3.9 or newer. From the repository root, run

```sh
python fixtures/soleana/blocks/verify.py
```

The [tests](fixtures/soleana/blocks/verify.py) build the [model](lean/Soleana.lean) with the [pinned toolchain](lean/lean-toolchain), check its [axiom dependencies](lean/CheckAxioms.lean) and send valid and invalid blocks to the [Lean kernel checker](lean/Check.lean). They include the transfer from section 6 of the Soleana whitepaper. A payout that preserves the total but credits the wrong amount must fail.

This earlier model proves balance conservation, one receipt per transaction and one fee per step. Its benchmark uses caller-supplied balances and a numeric binding. Use the protocol checker above for signatures, state commitments and block identity.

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
