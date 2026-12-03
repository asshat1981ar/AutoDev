# Claim ledger (floor)

`claim-ledger / floor` compares what a PR **declares** in the "Trust-boundary impact" section of the PR template with what the diff **touches**, using `scripts/boundary_map.json`. It is deterministic: no model, no secrets, no cached verdict, so editing the PR body re-runs the whole check.

## Reading it

The first line of the job summary is `declared: <categories|none> | derived: <categories|none>`.

| Result | Meaning |
|---|---|
| FAIL | A mapped category was touched but not declared (including "No trusted execution or authorization changes" ticked while a mapped path changed, or no parseable declaration). The only rule that can fail. |
| WARN | Over-declared category, empty "Commands run", unrecognised checked label, or a new `use forge_core::` outside `crates/forge-core/src/**`. Never blocks. |
| PASS | Declaration and diff agree. |

The fix for a FAIL is to correct the declaration in the PR body (or the diff).

## Mode

Repository variable `CLAIM_LEDGER_MODE`:

- `warn` (default): never blocks; a would-be FAIL prints a `::warning::`. A crash or a missing comparator on the base commit (the PR that introduced it, and PRs open when it merged) is a warning, not red.
- `enforce`: FAIL is red, and so is a crash or a missing comparator.

Run it in `warn` for a week. Flip to `enforce` only if fewer than 1 in 5 FAILs had to be overridden as false positives; otherwise narrow `scripts/boundary_map.json` or stay in `warn`. Adding `claim-ledger / floor` to a ruleset is a separate, deliberate step (key it to the GitHub Actions app).

## Known limits

- Dependabot PR bodies do not use the template, so `enforce` mode FAILs them on mapped paths. Acceptable in `warn`; decide before enforcing.
- `boundary_map.json` is only as good as AGENTS.md section 1 (checked by `scripts/check_harness_drift.py`). The `protocol` entry is template-derived and is not compared with AGENTS.md. A boundary path missing from the map is invisible to the floor.
- The ledger artifact (`ledger.json`) holds hashes and counts only, no PR text or file names.
- Measuring false positives on the last 30 merged PRs is a manual replay, not a unit test.
- A model-assisted "derive" phase is not built. It is only worth building if the replay shows the floor misses semantic boundary changes.
