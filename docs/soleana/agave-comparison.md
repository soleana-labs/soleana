# Compare Soleana with Agave

This test asks whether the two runtimes agree on genesis and every bank through the first epoch boundary. It builds both validator binaries, checks their identities and runs a separate integration test against each runtime. The test injects ticks. A 200 ms slot setting says nothing about the time a validator needs to produce or verify a block.

## Run locally

Use a clean checkout with the [Agave base](../../benchmarks/soleana/agave/reference.json) in its history. The runner requires Linux x86-64 with x86-64-v2 support, Git, tar, Python 3.11 or later, the [pinned Rust toolchain](../../rust-toolchain.toml) and the [Agave build dependencies](../../AGAVE.md). On Ubuntu 24.04 install the following packages in addition to Rust.

```sh
sudo apt-get install build-essential git ca-certificates python3 pkg-config libssl-dev libudev-dev zlib1g-dev libbz2-dev clang cmake libclang-dev libprotobuf-dev protobuf-compiler
```

From the repository root, choose a new output directory outside the checkout.

```sh
python3 -B benchmarks/soleana/agave/test_compare.py
python3 benchmarks/soleana/agave/compare.py ../soleana-comparison
```

The first command checks the pinned files and the comparison logic without building Rust. The second exports both Git revisions, builds the validators with separate Cargo targets and compiles the [same test](../../runtime/tests/soleana_slots.rs) against each runtime. The upstream export receives the test only after its validator has been built.

The default is three Cargo jobs, two Rayon threads and the development profile with debug symbols and incremental compilation disabled. Use `--jobs 1` to reduce peak memory. The runner sets `JEMALLOC_SYS_WITH_LG_VADDR` from the virtual address width in `/proc/cpuinfo`. This avoids an allocator startup crash when a VM reports zero bits to the build script.

For repeat runs, `--rocksdb /absolute/path/to/librocksdb.a` lets both builds link the same local static archive from a previous build of the pinned dependency. Its digest is recorded and checked again at the end. Omit that option to compile RocksDB from source twice.

## Reference ledger

The fixture uses Agave's Tower test genesis with a fixed creation time, zero fees, free rent and no epoch warmup. It activates the pinned feature registry at slot zero except for Alpenglow, the 100 million compute unit limit and the 350, 300 and 250 ms slot gates. It sets 64 ticks per slot, 3,125,000 ns per tick and 31,250 hashes per tick.

The 200 ms gate activates at slot zero. [Agave applies its limits in the following epoch](../../runtime/src/slot_params.rs), so the fixture sets the initial duration directly. With 32 slots per epoch, the expected values are

| Bank property | Slots 0 through 31 | Slots 32 and 33 |
| --- | ---: | ---: |
| Slot duration | 200 ms | 200 ms |
| Compute units per account | 24,000,000 | 12,000,000 |
| Compute units per block | 60,000,000 | 30,000,000 |
| Allocated account data in bytes | 100,000,000 | 50,000,000 |
| Entry bytes per slot | 10,485,760 | 5,242,880 |
| Data shreds per slot | 32,768 | 16,384 |
| Coding shreds per slot | 32,768 | 16,384 |

Each slot processes one signed transfer of 1,000,000 lamports. The test checks both balances and freezes the bank. It writes and restores full snapshots at slots 31 and 32 and checks the restored hashes, feature activations, limits and historical lookups.

## Read the results

`inputs.json` records both revisions, the workload digest, build settings, tool versions, CPU affinity, memory and disk space visible to the process. In a VM, record the host CPU and assigned resources alongside the results.

Each of `agave/` and `soleana/` contains command arguments, exit codes and elapsed nanoseconds in `commands.jsonl`, raw logs for each command and a `result.json` on success. A failed command leaves its log in place. Correct the cause and use a fresh output directory.

The runner requires the pinned genesis hash, matching feature identifiers and agreement on all 34 bank hashes. The executables embed different source revisions, so their file digests are recorded separately. Replay time includes test startup, account storage and snapshot I/O. These runs measure neither consensus nor Lean verification and cannot establish network throughput.
