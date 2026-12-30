# Offline verification from genesis

A producer holds a private ledger. Each verifier gets the pinned rules, a parent commitment and a single block. Genesis needs no parent. This experiment implements the transfer in [section 6 of the whitepaper](https://soleanalabs.com/whitepaper), account creation and closure, and a bounded Lean counter. It does not select a fork or participate in Agave consensus.

## Run and replay

Use a clean Ubuntu 24.04 checkout, Python 3.12, Bubblewrap and the [pinned Lean release](../../../lean/lean-toolchain). From the repository root, run

```sh
python3.12 -m venv lean/.venv
. lean/.venv/bin/activate
python -m pip install -r fixtures/soleana/protocol/requirements.txt
mkdir -p lean/out
python -B fixtures/soleana/offline/verify.py --out lean/out/offline.json
```

On hosts that restrict user namespaces, review [check.sh](check.sh) first. This variant uses noninteractive sudo for Bubblewrap and drops to UID and GID 65534 before reading the packet.

```sh
python -B fixtures/soleana/offline/verify.py --system-sandbox --out lean/out/offline.json
```

The runner checks [source hashes](sources.sha256) and the Lean revision, then builds the worker with warnings treated as errors. The [producer](producer.py) exits before any verification begins. For each request the runner starts a new sandbox with an isolated network, no home directory and no ledger or signing keys. A separate kernel process imports the rules for each statement. A missing sandbox or worker fails the run.

The JSON contains every request, including the random public keys and signed instructions needed to replay it. To check a saved payment after the build, run

```sh
python -c 'import json, sys
case = json.load(open("lean/out/offline.json"))["cases"]["payment-reuse"]
sys.stdout.buffer.write(bytes.fromhex(case["request_hex"]))' | sh fixtures/soleana/offline/check.sh
```

Append `--system-sandbox` to the shell command on restricted hosts. An accepted result includes the new slot, block ID, state root and ordered receipts. Exit codes 0, 1 and 2 indicate acceptance, rejection and no decision. Use only a verified parent. The suite checks that each accepted successor starts at a previously accepted tip.

## Private allocation

| Address | Record | Initial value |
| --- | --- | ---: |
| 0 | Fee collector, no spending key | 5 |
| 1 | Faucet | 1,000,000 |
| 2 | Counter | 254 |
| 3 | Approval for the immutable [counter](../../../lean/Soleana/Counter.lean) | 1 |
| 4 | Stake allocation, 60 delegated and 40 idle | 100 |
| 5 | Alice | 100 |
| 6 | Bob | 25 |

Genesis commits to exactly these records. The SHA-256 root is `b5c8f30fc0506edb60f91151fbcf83e3bbd756f49d370440543b5817ee627440`. The spendable token supply including collected fees is 1,000,130. Stake stays fixed under this profile. The [delegation tests](../../../docs/soleana/protocol.md) use their own state format. The deterministic genesis keys are public test fixtures. The two faucet recipients generate fresh keys on every run.

Each admitted instruction costs one token. Sending 40 leaves Alice with 59, Bob with 65 and the collector with 6. Trying to send 80 next transfers no principal and leaves balances of 58, 65 and 7. A payer unable to cover the fee cannot enter a block.

Creation requires proof of an empty address above 6. Closing a temporary account refunds its balance less one fee to another account of the same owner. A later creation at that address must prove absence again. Two ordered counter calls take 254 to 255 and then retain 255 on overflow. Receipt codes 0, 1 and 2 mean success, insufficient principal and counter overflow.

## Verification boundary

The [reader](reader.py) checks the parent, signatures, exact access set and two state roots. It compares its independently constructed statement with the type returned by the [kernel worker](../../../lean/CheckOffline.lean). The worker decodes the statement and supplied proof separately. Lean checks a closed term of type `Soleana.Offline.Valid header before rows after` under the [execution rules](../../../lean/Soleana/Offline.lean). The theorem binds the signatures as data. The signature library, SHA-256, tree reconstruction and the mapping from wire bytes to the theorem remain outside the Lean proof.

The worker audits dependencies against `propext`, `Classical.choice` and `Quot.sound`. Its proof grammar has no operation for importing a library, running code or adding an axiom. Limits are 6,144 packet bytes, 2,400 combined statement and evidence bytes, seven entries per view, two rows, 4,096 expanded proof nodes, 2,000,000 kernel heartbeats and recursion depth 2,048. The 30-second local subprocess timeout yields no verdict.

### Wire format

All integers are unsigned big-endian. Sizes are bytes. Byte strings retain their original order. Domain strings and proof tags are ASCII.

| Item | Contents in order |
| --- | --- |
| Request | Zero byte for genesis or byte 1 and the verified tip, followed by the packet |
| Tip | Slot (8), block ID (32), root (32) |
| Packet | Statement, shared Merkle frontier, one evidence term |
| Statement | Header, pre-view, row count (1), ordered rows, post-view |
| Header | `SLN3`, slot (8), parent slot (8), parent ID (32), pre-root (32), post-root (32) |
| View | Count (1), strictly increasing entries |
| Entry | Address (2), type (1), owner or digest (32), value (8) |
| Row | Message, Ed25519 signature (64), result code (1), fee (1) |
| Message | Operation (1), source (2), destination (2), amount (8), new owner (32), signer (32), nonce (8) |

Entry types 0 through 4 denote absence, tokens, counter, approval and stake. Absence has zero owner and value. The approval and counter pin the SHA-256 digest of the counter source. Operation codes 0 through 3 denote transfer, create, close and increment. Signer and nonce pairs must be unique within the block. Each signature covers `SLN3/message`, the header through the pre-root, the zero-based one-byte row index and the message. The ID hashes `SLN3/block` followed by the entire packet, including evidence.

The 16-level tree hashes `SLN3/leaf` and the entry for each occupied leaf. Empty leaves hash `SLN3/absent`. Each parent hashes `SLN3/node`, the left digest and the right digest. Every nonempty successor opens the collector, each source and destination, and the approval for a counter call. For each level from the leaves up, visit opened indices in ascending order. When the sibling is outside the opened set, supply 0 for the default subtree or 1 and a nondefault digest. Both roots use the same siblings. Genesis uses default siblings everywhere. An empty successor preserves its root and carries no frontier.

| Evidence | Kernel construction |
| --- | --- |
| `G` header `R` | Apply the genesis constructor to the fixed allocation. |
| `D` statement `RR` | Reduce the admission and whole execution equalities by reflexivity. |
| `T` statement `R` steps `R` | Compose single-step proofs. Use `P` for the reusable transfer theorem and `R` for other steps. Include the intermediate view after each nonfinal step. |

[Cases](cases.py) check both proof forms against identical statements and witnesses. Two signed children of one parent reach the same state in different orders. Both must pass and exchanging their terms must fail. Additional cases supply fresh signatures, recomputed roots and matching proof syntax for false claims, including a balanced but incorrect transfer.

## Reading the measurements

Use `--repeat 5` to check each accepted packet in five fresh processes. Rejected cases run once. JSON times are nanoseconds and memory figures are peak resident KiB by process. Producer peaks cover the process lifetime. Do not sum separate high-water marks.

* `proof_plan_ns` measures rule selection and intermediate arguments. `proof_encode_ns` measures encoding the term within `serialize_ns`, which covers the entire packet. `producer_ns` also includes signing, execution, tree work and block identity.
* `packet_bytes` excludes the request prefix. `proof_bytes` counts encoded evidence. `proof_nodes` counts the expanded Lean expression with repeated subterms. `decode_ns` includes reconstructing that expression.
* `kernel_ns` times declaration checking alone. `kernel_process_ns` includes process startup, decoding, imports and exit. `wall_ns` also includes sandbox setup, the reader and authentication. File caches can be warm. CPU times and Linux storage counters cover the indicated processes.

These samples exclude validator scheduling, transport, votes and finality. A local check below 200 ms cannot establish the network slot budget.
