# Lean program admission

SLN4 is a local ledger for testing [sections 8 and 10 of the whitepaper](https://soleanalabs.com/whitepaper). A developer submits Lean source, an executable and a certificate. The same kernel rule checks the genesis program and each later submission. A publisher can choose deposit amounts. The protocol fixes the entry points, asset, write permissions and exit behavior.

## Deploy two versions

Use a clean Ubuntu 24.04 x86-64 checkout with Python 3.12, Bubblewrap and [Lean 4.36.0](../../../lean/lean-toolchain). From the repository root, run

```sh
python3.12 -m venv lean/.venv
. lean/.venv/bin/activate
python -m pip install -r fixtures/soleana/protocol/requirements.txt
mkdir -p lean/out
dir=fixtures/soleana/admission
python -B "$dir/verify.py" --programs "$dir/First.lean" "$dir/Second.lean" --out lean/out/demo.json
```

The default sandbox uses unprivileged namespaces. If the host restricts them, review [check.sh](check.sh) and add `--system-sandbox`. That option uses noninteractive sudo for Bubblewrap and drops to UID and GID 65534 before parsing requests.

The first run generates a developer key and two users. It funds the developer, deploys [First](First.lean), accepts deposits, publishes [Second](Second.lean) and prints the two program IDs. Alice keeps her original claim. Bob requests migration, then both withdraw. Both versions remain callable. No private key is saved. Genesis uses a public test key derived from 32 bytes of value 1.

To try your own policies, copy both Lean files outside the repository. Change only the list in the declaration, preserving its spaces, UTF-8 encoding and final LF. Supply the two file paths after `--programs`. Use different, strictly increasing lists of one to eight integers between 1 and 255. A shared amount lets Bob migrate. Disjoint lists exercise rollback and withdrawal from the original program.

## Run the admission tests

```sh
python -B fixtures/soleana/admission/verify.py --out lean/out/admission.json
```

For a restricted host, run

```sh
python -B fixtures/soleana/admission/verify.py --system-sandbox --out lean/out/admission.json
```

The [runner](verify.py) checks the pinned revision and [source hashes](sources.sha256), builds the worker, then waits for the producer to exit. It runs every packet in a fresh offline process and repeats the suite twice with a resident kernel. Change the latter count with `--repeat N`. The worker reuses only its imported environment. Each check starts a separate task, and the environment containing the candidate theorem is discarded.

The [fixed request hashes](vectors.sha256) provide common inputs for local and hosted checks. The other cases include fresh keys. To replay an exact request from a saved run after building the worker, run

```sh
python -c 'import json, sys
case = json.load(open("lean/out/admission.json"))["cases"]["bob-consents"]
sys.stdout.buffer.write(bytes.fromhex(case["request_hex"]))' | sh fixtures/soleana/admission/check.sh
```

The request includes its parent tip. Check the parent chain back to the pinned genesis before trusting that tip. The runner does this for each accepted case. Exit codes 0, 1 and 2 mean accept, reject and unavailable. An unavailable worker cannot advance state. The check establishes local execution validity. Fork choice, validator integration and voting remain separate work.

## What can be deployed

[Vault.lean](../../../lean/Soleana/Vault.lean) defines a restricted Lean language. The executable consists of bytes 1, 2 and 3 followed by the accepted deposit amounts. The first three bytes select the only supported deposit, withdrawal and migration implementations. The interpreter dispatches directly on that byte list. It has no native intrinsics, mutable call targets, general loaders or external program calls.

The [developer compiler](producer.py) reconstructs the entire canonical file from numeric fields before running Lean in two fresh directories. Both runs must check the source theorem and evaluate `compile vault` to the same bytes. Extra declarations, imports, tactics and build instructions are outside the grammar. The verifier never runs submitted source. It reconstructs the canonical source from the executable and compares it byte for byte.

Every program must supply `Certified p code` under the pinned rules. The certificate instantiates `certify` with the source declaration, executable, support proof and exact compilation equality. The checker decodes the certificate separately from the executable in the statement. A program ID commits to the rule string in [codec.py](codec.py), publisher key, canonical source, executable and empty dependency list. An approval leaf at that address is permanent. An invocation opens the approval against the parent state, supplies the code and rechecks its certificate. Migration checks both programs.

The [block rules](../../../lean/Soleana/Admission.lean) require a checked step per row. A row binds the signed request, publisher, both executables, before and after values, outcome and fee. The block theorem binds the ordered rows and the digest of the exact body. [CheckAdmission.lean](../../../lean/CheckAdmission.lean) accepts only the fixed constructors and reflexivity proofs. Dependency checks allow `propext`, `Classical.choice` and `Quot.sound`. No publisher can submit a new axiom.

## Financial rules

The ledger begins with 1,000,000 test tokens in the faucet, 100 separate stake units and a vault accepting 5 or 10. The genesis key signs the allocation and faucet payouts. Admission has no publisher allowlist. The ledger has one asset and integer balances. Minting, burning, interest, delegation, changing authority and indirect spending are unavailable. No financial label is consulted.

| Action | Required authority and effect | Fee |
| --- | --- | ---: |
| Fund | Faucet signature moves principal to the named wallet. | 0 |
| Publish | Publisher signs the new address and must pay from its wallet. Genesis has a fixed initial deployment. | 1 after genesis |
| Deposit | Owner signs a supported amount into an empty position. | 1 |
| Withdraw | Owner releases the entire escrow to the same wallet, even with a zero wallet balance. | 0 |
| Migrate | Owner signs both IDs. The destination must be approved, distinct, empty and accept the whole amount. | 1 |

`due` is the escrow balance before a withdrawal, independent of its outcome. The [certificate](../../../lean/Soleana/Vault.lean) proves conservation including fees, rejection of unauthorized calls, a nonempty deposit policy, funded entry, unconditional full exit for an eligible holder and the exact result of migration. A successful migration empties the source, preserves the claim and cannot succeed twice on the same funds. There is no price, administrator or unlock condition. A user needs a valid signature, continued block production and inclusion of the request. Admission alone cannot guarantee inclusion.

A valid but unsuccessful deposit or migration retains the fee and rolls back the principal. Receipt 0 denotes success and 1 denotes a charged failure. An unsupported instruction, missing approval, bad signature, false receipt or unauthorized spend makes the candidate invalid. Rejected candidates collect nothing.

## Packet and limits

All integers are unsigned big-endian. Hashes use SHA-256 with distinct SLN4 domains. Identifiers and digests are 32 bytes. The canonical field definitions are in [codec.py](codec.py). The reader authenticates each row against the preceding root and requires the final root to match the header.

| Object | Encoding |
| --- | --- |
| Request | Byte 0 at genesis, otherwise 1 and a 72-byte verified tip, then the packet |
| Packet | Body length (4), body and one block proof |
| Body | `SLN4`, slot (8), parent ID, old and new roots, row count (1), ordered rows |
| Row | Message, Ed25519 signature (64), manifest for each nonzero ID, two views, status and fee (1 each), frontier |
| Message | Entry (1), owner, signer, source and destination IDs, amount (8) |
| Manifest | Publisher, source length (2), source, code length (1), code, dependency count (1, zero) |
| View | Wallet, source escrow, destination escrow, fees and faucet (8 each), then two one-byte approval flags |
| Proof | `B`, body digest, then two length-prefixed certificates and `R` per row |
| Certificate | One-byte length, then `V`, program ID and bytecode. A zero length denotes an absent program. |

Entries 0 through 5 select funding, deployment, deposit, withdrawal, migration and genesis. Each signature binds the header excluding the new root, the row index and the message. Each block ID hashes the entire packet including evidence. The 256-level state tree uses zero for absence. The frontier carries a two-byte count and ordered pairs of a two-byte missing-sibling index and digest. Indexing starts at the leaves and visits keys in increasing order. Default siblings are omitted. Both roots use the same frontier, so hidden subtrees cannot change.

One block accepts one row or two deployments. A nonempty certificate is 37 to 44 bytes excluding its length prefix. Two maximum deployments have a 127-byte block proof. The parser bounds the frame before allocation, the kernel input at 768 bytes, expanded terms at 4,096 nodes, kernel work at 2,000,000 heartbeats and recursion at 2,048. The fixed grammar keeps well-formed terms below these latter guardrails. A 20-second local timeout gives no verdict.

[Tests](cases.py) exercise both sides of the certificate and deployment limits with fresh keys and the genesis publisher. They check immutable identity, proof reuse, missing consent, duplicate deployments, false receipts, denied exits, hidden spending and rejected dependencies. The [reader](reader.py) reports framing, signature, parent, source, identity, state and proof failures separately. A kernel rejection covers a malformed term or a false proposition.

## Interpreting the report

The report includes public inputs, producer time, cold and repeated wall time, kernel time, proof bytes, decoded nodes and peak resident KiB. The first request of each series includes startup. Remaining time subtracts verification alone from 200 ms. Network propagation, leader work, concurrent load and signing a vote still need measurement.

The trusted boundary includes Ed25519 verification, SHA-256, address derivation, state openings, canonical parsing and the pinned build environment. The kernel checks the exact typed statement returned for comparison with the reader's independent reconstruction. This prototype covers the vault language only. It does not admit general Lean source, SBF binaries or Percolator.
