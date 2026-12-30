# Lean checker benchmark

This benchmark times one process running [Check.lean](../../lean/Check.lean).
It uses the [block fixtures](../../fixtures/soleana/blocks/verify.py) in their
declared order and requires the expected verdict on every request. Each
request contains its own starting balances. The checker discards each
extended Lean environment before the next request. Each request runs in
a fresh [Lean task](https://github.com/leanprover/lean4/blob/611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9/src/runtime/object.cpp#L877-L893)
so previous checks cannot consume its kernel heartbeat budget.

## Run

Use Git, Python 3.9 or later and the [pinned Lean release](../../lean/lean-toolchain).
From the repository root, create a virtual environment with
`python -m venv lean/.venv`. Activate it with `source lean/.venv/bin/activate`
on Linux or `.\lean\.venv\Scripts\Activate.ps1` in PowerShell.

```sh
python -m pip install -r benchmarks/soleana/requirements.txt
python benchmarks/soleana/test_run.py
python benchmarks/soleana/run.py
```

The default run uses two Lean threads, 10 warm-up rounds and 1,000 measured
rounds. Change the counts with `--warmup` and `--rounds`. Each round visits
every case once. The driver waits for each reply before sending the next
request. It builds the model and checks axiom dependencies before timing.

## Read a run

The driver prints the new output directory under `lean/out/`. Use `--out`
to name a different directory. Existing directories are never overwritten.

| File | Contents |
| --- | --- |
| `run.json` | Commit, working tree status, tools, commands, host resources, case order, expected verdicts, byte counts, hashes and summaries |
| `requests.jsonl` | Exact compact JSON sent for one round, one request per line in case order |
| `samples.csv` | Round, case, verdict and elapsed nanoseconds. Negative round numbers mark warm-up samples |

Use runs with `status` equal to `passed` and `dirty` equal to `false` for comparisons.
Check that the host, toolchain, thread limit, inputs and round counts match.
Compare `model_sha256` across clean builds of the same revision. A wrong
verdict, malformed response, checker crash or five-minute process timeout
fails the run. Keep the partial output when diagnosing a failure.

| Measurement | Boundary |
| --- | --- |
| `startup_ns` | Process launch through the ready line, including loading Lean and elaborating the driver. The OS file cache may be warm |
| `prepare_ns` | Decode JSON, check input bounds, reconstruct the statement and proof term |
| `kernel_ns` | Submit the declaration to Lean and obtain the verdict. Blank when preparation rejects the input |
| `checker_ns` | From the start of preparation through the verdict, before writing the reply |
| `round_trip_ns` | From writing a pre-encoded request to reading the reply, including local pipes and task scheduling |
| `proof_bytes` | UTF-8 size of the compact evidence object |
| `request_bytes` | UTF-8 size of claim and evidence together, excluding the line terminator |

Summaries use nearest ranks within each case after warm-up. The 99th and
99.9th percentiles require at least 100 and 1,000 samples respectively.
An early rejection contributes no kernel sample. The `ready` and `finished`
snapshots give cumulative process CPU time, resident memory and available
I/O counters. Subtract counters to isolate the request loop. Process I/O can
include pipes. Host disk counters include other programs. CPU affinity and
visible cgroup limits are recorded where available.

The producer, signed transactions, program deployment, Agave validator and
network are outside this workload. No rate derived here measures finalized
transactions or proves a voting deadline. A comparison with Agave requires
a common workload on the same hardware.
