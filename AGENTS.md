# Repository guidance for coding agents

## Soleana milestones

Before editing each chunk, read the current Soleana protocol whitepaper,
the team's *Soleana public testnet* plan and its *Soleana engineering milestones
and release tests* page. Compare them with the current branch. Identify the
selected milestone, the requirement under test and what would count as a pass.
Flag conflicts or missing sources before making a decision that depends on them.

Work on `main`. Do not open a pull request for your own changes. Complete the
selected chunk and run the documented checks from a clean checkout.

Before pushing to protected `main`, push the exact commit to a temporary tag
named `ci/<full commit SHA>`. Wait for the GitHub Actions `blocks` check on
that commit to pass. Push the same commit to `main` as a fast-forward, then
remove the temporary tag. If `main` moves, integrate the changes and retest.
Never bypass branch protection.

Verify the published commit and the checks on `main`. Report the results,
remaining gaps and anything left untested. Stop until the team selects
the next chunk.

## Cargo package names

This workspace contains both `agave-*` and `solana-*` packages. Do not infer a
package name from its directory. The authoritative Cargo package name is the
`name` field in the crate's `[package]` table.

Before running a package-scoped Cargo command, verify the name in the manifest.
