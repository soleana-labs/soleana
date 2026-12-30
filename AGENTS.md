# Repository guidance for coding agents

## Soleana milestones

Before editing each chunk, read the current Soleana protocol whitepaper,
the team's *Soleana public testnet* plan and its *Soleana engineering milestones
and release tests* page. Compare them with the current branch. Identify the
selected milestone, the requirement under test and what would count as a pass.
Flag conflicts or missing sources before making a decision that depends on them.

Keep each change on a review branch. Run the documented checks from a clean
checkout and report the results, remaining gaps and anything left untested.
Stop after the selected chunk until the team chooses the next one.

## Cargo package names

This workspace contains both `agave-*` and `solana-*` packages. Do not infer a
package name from its directory. The authoritative Cargo package name is the
`name` field in the crate's `[package]` table.

Before running a package-scoped Cargo command, verify the name in the manifest.
