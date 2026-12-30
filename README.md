# Soleana

A Lean-first Solana fork exploring whether validators can check a proof of every block before voting.

![Three linked blocks on the Soleana network](docs/soleana/banner.png)

## Current scope

The local model checks transfers, failures and fee accounting. A separate Percolator fixture tests the distribution of collateral after a trade. The Agave validator in this tree does not yet enforce these proofs. There is no public testnet or measured network throughput.

## Check the transfer model

Install [Lean with elan](https://lean-lang.org/install/). The toolchain is pinned in [lean/lean-toolchain](lean/lean-toolchain).

```sh
cd lean
lake build --wfail
lake env lean -DwarningAsError=true Check.lean
```

[The model](lean/Soleana.lean) proves that an admitted trace preserves the total balance, records one receipt per transaction and collects one fee per step. [The checker](lean/Check.lean) decodes a restricted proof language and checks a fresh theorem in the Lean kernel.

## Replay a perpetual trade

From the repository root, with Python 3.9 or newer and Git installed, run

```sh
python fixtures/soleana/percolator/verify.py
```

The first run fetches pinned revisions of [Percolator Lean](https://github.com/aeyakovenko/percolator-lean) and [lean-svm](https://github.com/aeyakovenko/lean-svm). The [20 reference cases](fixtures/soleana/percolator/results.csv) cover four position sizes and five closing prices. A separate check rejects a one-millionth shift in payout even when the total is unchanged.

## Lineage

Soleana starts at [Agave v4.5.2](https://github.com/anza-xyz/agave/tree/cc3309b573fc46ea7e5beece3bcfb2b455cf3599). The [upstream build guide](AGAVE.md) describes Agave. Inherited publishing jobs are inactive in this fork. See [LICENSE](LICENSE) and the [Percolator license](fixtures/soleana/percolator/UPSTREAM-LICENSE.txt).
