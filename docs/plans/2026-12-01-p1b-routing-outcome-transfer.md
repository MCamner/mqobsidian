# P1-B Routing-Outcome Transfer Implementation Plan

## Goal

Move routing outcomes from mq-agent's runtime store into the vault's durable
history through the existing write gate, with an explicit, resumable transfer
that reports every record it did not add and a read-only view of the remaining
drift.

Parent plan: [operational-memory-loop.md](operational-memory-loop.md), P1-B.

## Owner repo

mqobsidian (write gate, batch transfer, transfer-status contract).

## Secondary repos

- mq-agent: transfer request and read-only drift status.
- mq-hal: read-only view over the mq-agent status command.

## Architecture boundary

- mqobsidian owns `routing/outcomes.jsonl`, the write gate
  `scripts/record-routing-outcome.py` and the record of the last transfer.
- mq-agent owns its runtime store and decides when to request a transfer; it
  never writes the vault file itself.
- mq-hal only reads mq-agent JSON output and shows it verbatim.

## Findings (2026-12-01)

| Piece | State |
| --- | --- |
| Write gate | Validates one record per invocation against the canonical schema plus PASS/escalation invariants and sensitive-material patterns; appends under `flock`; identical retries are no-ops; a corrupt existing line blocks appends |
| Identity | Duplicates are detected only by full canonical equality. A record with an existing `run_id` but different content would be appended as a second record: a conflict passes silently |
| Transfer | Documented as a shell loop: one process per record, rereading the whole destination each time; no count of added, present or rejected records |
| Runtime store | `~/.mq-agent/route-outcomes.jsonl` or `MQ_AGENT_ROUTE_OUTCOMES`; the docs also suggest pointing that variable at the vault file, so source and destination can be the same file |
| Real data | Runtime 164 records, vault 163. All 164 pass the gate; `run_id` is unique in both and no `run_id` conflicts. The one runtime-only record links to a complete execution outcome (14 of 14 steps) with a runtime fingerprint, so it appears to be a real run |
| Health | Nothing reports transfer drift or the last transfer |

## Non-goals

- No automatic or scheduled transfer; every transfer is explicitly invoked.
- No change to `mq.model-route-outcome.v1`, the gate's invariants or record meaning.
- No rewrite, reordering or deduplication of existing history; append only.
- No synthetic records in the live stores. Negative cases run on scratch copies.
- No change to routing readiness, divergence or promotion.

## Approval gates

- Before file writes: no (local branches)
- Before commit: yes
- Before push/merge: yes, per repo
- Before the live transfer in Task 4: yes

## Test gates

```bash
# mqobsidian
uv --directory memory run python -m pytest -q ../tests/test_record_routing_outcome.py ../tests/test_routing_transfer_status_contract.py
./release-check.sh

# mq-agent
uv run pytest -q tests/test_route_outcome_transfer.py
uv run mypy mq_agent/ tests/ --ignore-missing-imports
uv run ruff check mq_agent tests

# mq-hal
bash tests/outcomes-smoke.sh && ./release-check.sh
```

## Rollback

Each repo lands as its own PR; revert it. The transfer only appends, so a
mistaken live transfer is undone by restoring `routing/outcomes.jsonl` from the
copy taken before Task 4. The transfer-status file is local state.

### Task 1: mqobsidian batch transfer through the write gate

**Files:**

- Modify: `scripts/record-routing-outcome.py` (`--from-jsonl SRC`, `--check`, `--apply`, `--json`)
- Create: `schemas/routing-transfer-status.v1.json`, `examples/routing-transfer-status.example.json`
- Modify: `tests/test_record_routing_outcome.py`; create `tests/test_routing_transfer_status_contract.py`
- Modify: `docs/ROUTING_OUTCOMES.md`, `docs/memory-model.md`, `.mq/repo-contract.json`, `CHANGELOG.md`

**Steps:**

1. Identity is `run_id`. A source record whose `run_id` already exists with
   different content is a conflict: reported, never appended.
2. Validate every existing destination line first; any invalid line aborts
   with nothing written.
3. Validate each source line with the existing gate; reject invalid ones with
   line number and reason. Source and destination must be different files.
4. `--check` (default) computes the report and writes nothing. `--apply`
   appends all new valid records in one locked write with `fsync`, then records
   `routing-transfer-status.v1` in `routing/transfer-status.json`.
5. Report examined, added, already present, rejected, conflicts, source-only
   remaining and destination-only counts. Exit 1 when anything was rejected or
   conflicted; valid records are still added.
6. Tests: new record added; rerun adds nothing; invalid, sensitive and
   conflicting records rejected and visible; corrupt destination aborts with
   nothing written; same-file refusal; an interrupted append resumes cleanly.

**Commit suggestion:** `feat(routing): batch outcome transfer through the write gate`

### Task 2: mq-agent transfer request and drift status

**Files:**

- Modify: `mq_agent/main.py` (`route outcomes transfer [--confirm] [--json]`, `route outcomes status [--json]`)
- Create: `mq_agent/tools/route_outcome_transfer.py`, `schemas/route_outcome_transfer_status.schema.json`
- Vendor: `routing-transfer-status.v1`
- Create: `tests/test_route_outcome_transfer.py`

**Steps:**

1. `transfer` delegates to the vault script with the resolved runtime store as
   source; it only checks unless `--confirm`.
2. `status` runs the script's `--check --json` and reads the last transfer
   record. It reports `unavailable` when either store or the script cannot be
   read, never `synchronized`.
3. Declare the output contract as produced.

**Commit suggestion:** `feat(route): request outcome transfer and report drift`

### Task 3: mq-hal outcome-transfer view

**Files:**

- Create: `hal/outcomes.py`, `hal/outcomes_view.py`, `tests/outcomes-smoke.sh`
- Modify: `bin/mq-hal`, `release-check.sh`, `.mq/repo-contract.json`, docs

Same transport and presentation rules as `mq-hal exports`.

**Commit suggestion:** `feat(hal): routing outcome transfer view`

### Task 4: End-to-end verification

1. Copy `routing/outcomes.jsonl` to scratch.
2. `route outcomes status`: one source-only record, no conflicts.
3. `route outcomes transfer --confirm`: one added, 163 already present.
4. Rerun: zero added. Status shows no drift; `mq-hal` shows the last transfer.
5. Scratch copies only: malformed, sensitive and conflicting records rejected
   with history byte-identical; a corrupt destination aborts.
