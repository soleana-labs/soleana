# Local block protocol, rules 2

This specification covers the small execution ledger in [Protocol.lean](../../lean/Soleana/Protocol.lean). The public entry point is [reader.verify](../../fixtures/soleana/protocol/reader.py). Given a packet and a verified parent, it returns the next slot, block identifier and state root. Only genesis accepts an absent parent. A valid transition establishes neither fork choice nor finality.

## Run the checks

Use a clean Ubuntu 24.04 checkout, Python 3.12 and the [pinned Lean release](../../lean/lean-toolchain). Install `bubblewrap`, `python3-venv` and `util-linux`. Follow the [setup commands](../../README.md#check-the-block-statement) from the repository root.

The default worker uses unprivileged namespaces. On a dedicated Linux build machine where those namespaces are restricted, the following command uses noninteractive sudo to create the namespaces. The worker drops to UID and GID 65534 before starting Lean.

```sh
python -B fixtures/soleana/protocol/verify.py --system-sandbox
```

Both modes create a separate network namespace. The worker sees the system tools, the Lean installation, the built modules and the pinned checker read-only. It receives block bytes on standard input. Never put validator keys in these mounts. There is no fallback to an unsandboxed process.

Append `--out /tmp/soleana-protocol.json` with a new filename to record packet sizes, proof sizes, kernel timings and verdicts. Timings exclude the signature checks, parsing, process startup and networking. The [reference vectors](../../fixtures/soleana/protocol/vectors.json) give the exact block IDs and state roots for genesis, the transfer and the subsequent failure. The [source pins](../../fixtures/soleana/protocol/sources.sha256) cover the rules and trusted reader. Review changes to those files before updating their hashes.

## What the kernel checks

`Valid header pre rows post` is the only accepted proposition. The Python reader decodes the payload with fixed-width structures. The [Lean reader](../../lean/CheckProtocol.lean) walks the bytes independently and builds the proposition from constructors and numeric literals. Python compares its own rendering with the actual kernel type. A successful response for a different type cannot advance the parent.

The evidence decoder builds a closed proof term from the proof bytes alone. At genesis the kernel reduces both expected openings to the pinned allocation. On a successor it checks the header and duplicate rules and reduces the complete ordered execution to the claimed ledger. The kernel recomputes the ranked schedule from each ledger. Every instruction supplies its receipt, including the fee on a failed transfer.

The trusted Python checks cover SHA-256, Ed25519, the verified parent and the two complete state openings. Lean checks the resulting signer identities and their authority. The model assumes correct cryptographic verification, a trusted local build and a previously verified parent. It carries the whole small ledger. Authenticated paths for individual accounts, missing keys and arbitrary programs remain outside this format.

## Allocation and transitions

The deterministic [fixture keys](../../fixtures/soleana/protocol/reference.py) use repeated-byte test seeds 1 through 6 for the faucet, Alice, Bob, two stake holders and the first operator. The first four balances are 1,000,000, 100, 25 and 5, in faucet, Alice, Bob and fee account order. The whitepaper's 40-unit transfer leaves Alice with 59, Bob with 65 and fees at 6. An attempted transfer of 80 then changes only Alice's balance and the fee account.

| Kind | Authority and input | Effect |
| --- | --- | --- |
| 0 | The source signs. Source and destination are different indices in 0 through 2. Amount is positive and the source can pay one unit. | Charge one fee. Move the entire principal on success. Insufficient principal yields code 1 and retains the fee. |
| 1 | A new nonzero operator key signs for the empty second position. Source, target and amount are zero. | Register once with zero weight. No balance check, rent, recurring admission charge, replacement or closure. |
| 2 | Holder A signs for source 0 or B for 1. Amount is zero. Target is a registered position 1 or 2, or 0 to withdraw delegation. | Queue the holder's entire allocation. The last authorized instruction wins. Withdrawal leaves the stake with its holder. |

All successes use code 0. Registration and delegation have zero fee. Other failures invalidate the block. A signer and nonce pair occurs at most once per block. Each signature covers the exact parent, slot and row position, preventing reuse in a later block.

Holder A owns 60 voting units and initially delegates them to position 1. Holder B owns 40 unassigned units. Before the first instruction of slots divisible by 32, pending choices become active. A change at slot 32 first applies at slot 64. A registered operator receives the sum of its live delegations. The schedule sorts by descending weight, with position 1 first on ties. Voting reads that weight. Leader tickets partition the same total into consecutive intervals of those lengths. Zero weight gives no tickets. Drawing tickets and verifying consensus votes remain separate operations.

`Stake.fixedSupply` includes idle units. `Valid.invariants` proves token conservation, fee accounting and the stake result from governance instructions alone. `independentBalances` proves that two accepted blocks with equal starting stake, slot and governance have equal resulting stake and schedules. `delegation`, `activation`, `Valid.identities` and `leaderWeights` cover authority, epoch timing, unique identities and ticket widths. Splits, merges, deposits, arbitrary program calls and other unmodeled operations have no accepted instruction.

## Canonical bytes

Integers are unsigned, fixed-width and big-endian. Sizes below are bytes. Keys and signatures preserve their original byte order. Concatenation introduces no separators or padding. The worker first reads a two-byte frame length from 1 through 2,515. The length covers the packet only. Truncated frames cannot yield a tip.

| Name | Fields in order |
| --- | --- |
| Header | Chain 1, rules 2 and program 1 as one byte each. Slot and parent slot as eight bytes each. Parent block ID, pre-root and post-root as 32 bytes each. |
| Ledger | Four eight-byte balances, second operator key (32, zero if empty), live choices A and B and pending choices A and B (one each). |
| Opening | Ledger followed by two ranked pairs of operator key (32) and voting weight (1). |
| Message | Kind (1), signer key (32), nonce (8), source (1), target (1), amount (8). |
| Rows | Count (1, at most 8), then each message followed by code (1), fee (1) and signature (64). |
| Payload | ASCII `SLN2`, header, pre-opening, post-opening and rows. |
| Genesis evidence | ASCII `G`, header, ASCII `R`. |
| Successor evidence | ASCII `N`, header, pre-ledger, post-ledger, rows, ASCII `RR`. |
| Packet | Payload followed by exactly one evidence term. |

Genesis has zero slot, parent slot and parent ID, identical roots and empty rows. Successors advance one slot. The following domain strings are ASCII. The operator `||` denotes concatenation.

```text
state root    = SHA256("SLN2/state" || opening)
signed bytes  = "SLN2/message" || header without post-root || zero-based row index (1) || message
block ID      = SHA256("SLN2/block" || payload || evidence)
```

The theorem omits its own evidence. The ID used to name a candidate includes that evidence. Each `R` supplies reflexivity for one kernel reduction. There is no wire instruction for an arbitrary name, axiom, tactic, plugin or source file. The checker audits dependencies against `propext`, `Classical.choice` and `Quot.sound`. Each proof uses a fresh task, the original imported environment, 2,000,000 kernel heartbeats and recursion depth 2,048. An exceeded deterministic bound rejects the term. A local deadline, memory interruption, worker failure or inconsistent reply yields no decision. Neither outcome advances state.

## Native transition inventory

This is the boundary between the [Agave comparison](agave-comparison.md) and the closed local ledger. No Agave write is imported into the proved state. The upstream validator remains available for comparison and cannot serve as a proof-enforcing validator.

| Agave write path | Local rule or exclusion |
| --- | --- |
| [Genesis accounts and capitalization](../../runtime/src/bank.rs#L3413) | `Valid.start` fixes all keys, balances and delegation choices. No extra accounts. |
| [Parent bank and slot preparation](../../runtime/src/bank.rs#L2067), [clock](../../runtime/src/bank.rs#L2581), [recent hashes](../../runtime/src/bank.rs#L3213) | Header and verified parent replace history inputs. No clock oracle, writable sysvars or hash queue. |
| [Epoch transition](../../runtime/src/bank.rs#L1900), [feature changes](../../runtime/src/bank.rs#L5220) | `boundary` applies pending delegations. The rule and program versions stay fixed. |
| [Account creation and system transfer](../../programs/system/src/system_processor.rs#L150), [transaction processing](../../svm/src/transaction_processor.rs#L456) | Only fixed-account transfers and the single registration slot exist. No allocation, owner reassignment or external calls. |
| [Success and rollback writes](../../runtime/src/account_saver.rs#L54), [commit](../../runtime/src/bank.rs#L4600) | `pay` and `effects` check ordered balances and receipts. Failure can retain only the fee. |
| [Fee distribution](../../runtime/src/bank/fee_distribution.rs#L90), [rent](../../runtime/src/bank.rs#L2860) | One token goes to the fixed fee account. No automatic distribution, burn, rent or refund. |
| [Stake snapshot](../../runtime/src/bank.rs#L2740), [vote accounts](../../programs/vote/src/vote_processor.rs), [identity ranking](../../runtime/src/epoch_stakes.rs#L69) | Only `edit` changes registration and pending choices. The roster uses distinct Ed25519 identities. No native vote writes, BLS registration or lockouts. |
| [Admission filter](../../vote/src/vote_account.rs#L211), [recurring charge](../../runtime/src/bank.rs#L2794) | Both excluded. A token balance cannot qualify, remove or reduce an operator's stake. |
| [Reward and rent adjustments](../../runtime/src/bank/partitioned_epoch_rewards/distribution.rs#L257) | No reward, commission, inflation or stake credit. |
| [Program cache and loading](../../runtime/src/bank.rs#L1648) | Only the immutable version 1 instruction set. No loader writes or upgrades. |
| [Freeze and deferred writes](../../runtime/src/bank.rs#L3291), [bank hash](../../runtime/src/bank.rs#L5589) | No additional fee, incinerator or history writes. The full opening determines the local root independently of the Agave bank hash. |
