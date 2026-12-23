# P1-A Fresh Exports Implementation Plan

## Goal

Give workflows an explicit, validated way to refresh the canonical export
bundle and a read-only way to see whether the real consumer would accept it,
so a stale bundle is visible before a workflow fails on it.

Parent plan: [operational-memory-loop.md](operational-memory-loop.md), P1-A.

## Owner repo

mqobsidian (export builder, refresh command, refresh-status contract).

## Secondary repos

- mq-agent: refresh orchestration and the consumer-side status command.
- mq-hal: read-only health view over the mq-agent status command.

## Architecture boundary

- mqobsidian owns the export builder, the bundle and the refresh-status record.
- mq-agent decides when to request a refresh and reports consumer readiness by
  running its own `load_canonical_exports`; it never writes `exports/` itself.
- mq-hal only reads `mq-agent` JSON output; it never reads the vault directly.

## Findings (2026-12-01)

Inventory of the existing producer and consumers, done before planning:

| Piece | Where | State |
| --- | --- | --- |
| Builder | `scripts/build-truth-exports.py` `rebuild()` | Stages, validates, swaps atomically; previous bundle kept on failure; `mark_drift()` exists |
| Rebuild trigger | `memory/commands/memory_cli.py` transition verbs | Rebuilds only after an applied transition |
| Missing trigger | mq-agent `run_pipeline` | Runs `score --apply` and `learn-writeback`, never rebuilds; scores change, exports do not |
| Manual trigger | `python3 scripts/build-truth-exports.py` | No workflow calls it |
| Consumer | mq-agent `load_canonical_exports` | Strict: schema, drift, path, future-dated and `max_manifest_age_seconds` (86,400) checks |
| Consumer tests | mq-agent `tests/test_obsidian_inbox_contract.py` | Stale, future-dated, drifted, missing and malformed already covered |
| Builder tests | `tests/test_build_truth_exports.py` | Failed validation leaves previous bundle untouched |
| Health | mq-hal | Nothing reads export age or consumer readiness |

Exercised on 2026-12-01: a bundle built into a scratch vault from current
sources validated with no problems and the real consumer accepted it (18 inbox
items). The live `exports/` bundle (generated 2026-10-17) is rejected:
`canonical surface is stale: inbox`. The gap is triggering and visibility,
not the builder or the consumer.

## Non-goals

- No daemon, timer or launchd job in mqobsidian; every refresh it performs is
  explicitly invoked. Superseded 2026-12-23 by operator decision: macos-scripts
  owns an opt-in LaunchAgent (`mqlaunch export-refresh`, macos-scripts#348) that
  invokes the same `mq-agent obsidian exports refresh --confirm` every 6 hours,
  because the bundle otherwise outlived its one-day max age for weeks. The
  builder, validation and max age are unchanged.
- No change to `max_manifest_age_seconds`, consumer validation or surface schemas.
- No timestamp touch without a full rebuild from source.
- No change to scoring, promotion or routing behavior.

## Approval gates

- Before file writes: no (local branches)
- Before commit: yes
- Before push/merge: yes, per repo
- Before deletion/settings changes: yes

## Test gates

```bash
# mqobsidian
python3 -m pytest tests/test_build_truth_exports.py memory/commands/tests/test_memory_cli.py -q
python3 scripts/validate-export.py
./release-check.sh

# mq-agent
uv run pytest tests/test_obsidian_inbox_contract.py tests/test_obsidian_exports_cmd.py -q
uv run ruff check mq_agent tests

# mq-hal
python3 -m pytest tests/test_exports.py -q
```

## Rollback

Each repo lands as its own PR; revert the PR. `exports/` is regenerable and the
builder already keeps the previous bundle when a rebuild fails. The
refresh-status file is local state and can be deleted without effect on the
bundle.

### Task 1: mqobsidian `memory_cli export`

**Purpose:** one explicit, scriptable refresh entrypoint that records its outcome.

**Files:**

- Modify: `memory/commands/memory_cli.py` (new `export` subcommand)
- Create: `schemas/export-refresh-status.v1.schema.json`
- Modify: `memory/commands/tests/test_memory_cli.py`
- Read-only reference: `scripts/build-truth-exports.py`

**Steps:**

1. `export` without `--apply` builds and validates into staging only and prints the result.
2. `export --apply` calls `rebuild()`; `--json` prints the outcome.
3. Every `--apply` attempt writes `memory/local/export-refresh.json`
   (`export-refresh-status.v1`: `attempted_at`, `ok`, `problems`, `generated_at`
   of the published bundle). A failed attempt keeps the previous bundle and
   still records the failure. Exit code 1 on failure.
4. Tests: success, validation failure, exception during build (interrupted
   refresh) — all three leave a consistent bundle and an accurate record.

**Expected result:** a failed refresh is visible in the record and the exit
code; the bundle on disk is either the new valid one or the previous one.

**Commit suggestion:** `feat(memory): explicit export refresh with recorded outcome`

### Task 2: mq-agent `obsidian exports status`

**Purpose:** read-only consumer readiness, never raising.

**Files:**

- Modify: `mq_agent/memory/inbox_pipeline.py` (`export_status()`)
- Modify: `mq_agent/main.py` (`obsidian exports status [--json]`)
- Create: `tests/test_obsidian_exports_cmd.py`

**Steps:**

1. Run `load_canonical_exports`; report `consumer_ready` plus the rejection reason.
2. Report per-surface `generated_at` and age, `max_manifest_age_seconds`, and the
   last refresh record when present (missing record reported as absent, not ok).
3. Tests: fresh, stale, future-dated, missing index, drifted, malformed; status
   exits 0 and reports, while existing consumers keep failing closed.

**Commit suggestion:** `feat(obsidian): read-only canonical export status`

### Task 3: mq-agent `obsidian exports refresh` and pipeline trigger

**Purpose:** the explicit places where mq-agent requests a refresh.

**Files:**

- Modify: `mq_agent/memory/inbox_pipeline.py` (`run_pipeline` export stage)
- Modify: `mq_agent/main.py` (`obsidian exports refresh [--apply]`)
- Modify: `tests/test_obsidian_exports_cmd.py`

**Steps:**

1. `refresh` delegates to `memory_cli export` through `run_mqobsidian_cli`.
2. `run_pipeline` adds an export stage after `score --apply` (dry-run stays dry).
3. A failed export stage marks the pipeline result failed and carries the problems.

**Commit suggestion:** `feat(obsidian): request export refresh after scoring`

### Task 4: mq-hal export health

**Purpose:** operator-visible export age, validation, refresh failure and readiness.

**Files:**

- Create: `hal/exports.py` (via `run_agent(["obsidian", "exports", "status", "--json"])`)
- Modify: HAL command registration and dashboard alert source
- Create: `tests/test_exports.py`

**Steps:**

1. Map status to OK / STALE / REFRESH_FAILED / UNAVAILABLE; never infer OK from a missing record.
2. Tests use recorded JSON fixtures; no vault access.

**Commit suggestion:** `feat(hal): canonical export health view`

### Task 5: End-to-end verification

1. `mq-agent obsidian exports status --json` on the real vault: `consumer_ready: false`, stale.
2. `mq-agent obsidian exports refresh --apply`.
3. Status: `consumer_ready: true`; `mq-agent obsidian inbox list` succeeds.
4. mq-hal shows OK; then a forced validation failure shows REFRESH_FAILED with the previous bundle intact.
5. Record evidence in each PR; tick P1-A boxes in the parent plan only afterwards.
