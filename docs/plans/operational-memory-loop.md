# Operational Memory Loop Plan

Roadmap entry: [ROADMAP.md](../../ROADMAP.md#priority-close-the-operational-memory-loop).

**Status:** planned (2026-11-29). Nothing below is implemented.

The contracts, writers and consumers already exist. The missing delivery is a
reliable path from current source evidence to usable durable memory, with visible
failure when that path breaks. Implement this before adding retrieval channels
or changing routing policy. Reuse the existing contracts and write gates.

## Verified baseline and limits

The read-only inspection on 2026-11-29 found:

- Canonical inbox, scores, evidence and promotion-policy exports were generated
  on 2026-10-17. The policy allows 86,400 seconds; mq-agent's actual consumer
  rejected the inbox as stale. The freshness guard works; timely regeneration
  and operational reporting are the gap. `drift: false` is not proof of freshness.
- Runtime held 164 routing outcomes; the vault held 163. Content comparison found
  one runtime-only record and no vault-only records. The documented transfer is
  manual, despite an existing schema-validating, idempotent append gate.
- Vault retrieval evaluation had one feedback signal and returned
  `insufficient_corpus=true`; there were no signals scoped to mqobsidian.
  The separate mq-agent Feedback Engine reported 20 experiments. Experiments
  are not interchangeable with `feedback-signal.v1` usage judgments and must
  not be copied into that surface as if they were the same evidence.

These are dated observations, not permanent counters or assertions about every
installation. Sources: [truth surfaces](../TRUTH_SURFACES.md),
[routing outcomes](../ROUTING_OUTCOMES.md),
[feedback contract](../FEEDBACK_LOOP.md), `scripts/eval-retrieval.py` and
mq-agent's `load_canonical_exports` consumer.

## Responsibility and safety boundary

| Owner | Responsibility |
| --- | --- |
| mqobsidian | Canonical schemas, durable records, export materialization and validation rules |
| mq-agent | Explicit refresh/transfer orchestration, source discovery and usage-feedback production |
| mq-mcp | Existing authorized execution interfaces and path/approval boundaries |
| mq-hal | Read-only health, freshness, transfer drift and degraded-mode reporting |
| macos-scripts / mqlaunch | Delegate to the owning interfaces; do not add a second writer or truth store |

No new daemon, implicit cloud fallback, automatic promotion or automatic routing
activation is part of this delivery. Private evidence stays local and gitignored.
The checks below are future acceptance criteria; all remain unchecked.

## P1-A — Fresh exports that the real consumer can use

**Goal:** regenerate canonical exports from validated current source state and
expose stale or failed refreshes before a workflow attempts to consume them.

- [x] Identify the existing producer and consuming workflows; define where mq-agent explicitly requests refresh and where it only reports status. Refresh: `mq-agent obsidian exports refresh --confirm` and the `memory inbox-cochange` export stage; status: `mq-agent obsidian exports status`.
- [x] Reuse the canonical export builder and index discovery; validate every required surface, source evidence and applicable revision before publishing a coherent bundle. `memory_cli export` drives the existing `rebuild()` (#158).
- [x] Preserve the last valid bundle if generation fails; make the failure visible and keep expired data blocked. Do not refresh timestamps without rebuilding from source. Failures are recorded as `export-refresh-status.v1`; the interrupted-swap gap is closed (#158).
- [x] Add read-only mq-hal health reporting for export age, configured maximum age, validation result, refresh failure and affected consumer readiness. `mq-hal exports` (mq-hal #73) shows mq-agent's report verbatim, with no thresholds of its own.
- [x] Exercise the real mq-agent consumer against a newly generated bundle: required surfaces are accepted and freshness remains within the existing policy. Done 2026-12-01; see the evidence below.
- [x] Add regression coverage for expired, future-dated, missing, malformed and drifted surfaces, plus interrupted refresh and preservation of the previous valid bundle. mqobsidian #158, mq-agent #462 and #463, mq-hal #73.

**Delivered 2026-12-01** (mqobsidian #158, mq-agent #462 and #463, mq-hal #73).
Evidence from the real vault:

- Before: `consumer ready: no` (`canonical surface is stale: inbox`, bundle
  from 2026-10-17), `obsidian inbox list` exited 1, no refresh record.
- `mq-agent obsidian exports refresh --confirm` published a bundle generated
  2026-12-01T14:01:58Z. After it, `consumer ready: yes`, `inbox list` returned
  18 candidates, `mq-hal exports` showed every surface 5 s old, and the record
  validated as `export-refresh-status.v1` with `ok: true`.
- A forced failure on a scratch copy (a policy with
  `max_manifest_age_seconds: -1`) exited 1, left the bundle byte-identical, and
  both mq-agent and mq-hal showed the failed attempt with its problem and the
  still-current bundle's `generated_at`.

Freshness is not automatic. The bundle goes stale 86,400 s after a refresh
unless `refresh --confirm` or `memory inbox-cochange` runs again. That follows
from the non-goals (no daemon or timer); `mq-hal exports` shows when it happens.

## P1-B — Validated, idempotent routing-outcome transfer

**Goal:** close the gap between mq-agent's runtime outcome store and the durable
vault history without bypassing the existing writer or changing record meaning.

- [x] Define an explicit mq-agent transfer command or workflow through the existing vault write gate; keep source and destination discovery configurable and local. `mq-agent route outcomes transfer --confirm` (mq-agent #464) passes the runtime store to `record-routing-outcome.py --from-jsonl` (#160).
- [x] Transfer missing records through `record-routing-outcome.py` validation, preserving original records, identities, verification and acceptance distinctions. Every line goes through the single-record gate and is stored in its canonical form.
- [x] Report examined, added, already-present and rejected records, together with remaining source/destination differences; never silently skip invalid evidence. Rejections carry line and reason; conflicts carry the `run_id`.
- [x] Preserve append-only history and idempotent retries. An interrupted run must be safely resumable; conflicting identities or corrupt existing JSONL must fail visibly. A torn last line aborts with its line number (exit 2); it is not repaired automatically.
- [x] Expose transfer drift and the last successful transfer in read-only mq-hal health output; do not label inaccessible stores as synchronized. `mq-agent route outcomes status` reports `in-sync`, `drift` or `unavailable`; `mq-hal outcomes` (mq-hal #74) shows it verbatim.
- [x] Prove end to end that a valid missing runtime record reaches the vault, a second run adds nothing, and malformed, sensitive or conflicting records are rejected without corrupting history. Done 2026-12-01; see the evidence below.

**Delivered 2026-12-01** (mqobsidian #160, mq-agent #464, mq-hal #74, all
merged). The merges of #464 and #74 waited several hours for macOS-hosted
runners. GitHub reported ARM64 runner capacity constraints; #74 passed after
switching its parity job to `macos-15-intel`. The evidence below was produced
with mqobsidian `main` and the branch of mq-agent #464, which merged unchanged.

- Before: `state: drift`, `examined 164, already_present 163, source_only 1`.
  The waiting record links to a complete execution outcome (14 of 14 steps).
- `route outcomes transfer --confirm` added 1 record
  (`route-9fc2ff026492d441`). The first 163 lines of history stayed
  byte-identical. A rerun added 0. Afterwards: `state: in-sync`, and
  `mq-hal outcomes` showed the last transfer as `ok`.
- Scratch copies only: a source holding one valid, one malformed, one
  sensitive and one conflicting record added the valid one, rejected two with
  line and reason, reported the conflict by `run_id`, and exited 1 with the
  existing history unchanged. A history with a torn last line aborted with
  exit 2 and was left byte-identical.

## P2-C — Feedback from real context-pack use

**Goal:** measure whether delivered context was useful, missing, noisy or stale
before proposing changes to retrieval or memory selection.

- [ ] Connect the existing mq-agent feedback producer to an explicit post-task workflow for genuinely used context packs; retain traceability to the pack, task class and judged blocks.
- [ ] Store only schema-valid `feedback-signal.v1` judgments on the existing local feedback surface; exclude raw prompts, private file content and unreviewed model output.
- [ ] Report coverage by repository/task class and evidence sufficiency with the existing evaluator; keep freshness separate from relevance and never treat absent judgments as success.
- [ ] Collect representative operator-reviewed usage judgments until the configured evaluation minimum is met. Do not manufacture tasks or labels to raise counters.
- [ ] Keep Feedback Engine experiments and usage judgments distinct; any relationship between them must be explicit and preserve their separate schemas and meaning.
- [ ] Verify a real pack-to-feedback-to-evaluation flow and negative cases for invalid signals and insufficient evidence. Recommendations remain reviewable proposals, not automatic memory or policy changes.

**State 2026-12-01: open, blocked on real evidence, not on code.** The producer
(`mq-agent context feedback`), the `feedback/` surface and the evaluator
(`scripts/eval-retrieval.py`) already exist. The surface holds one signal and
the evaluator reports `insufficient_corpus=true`. What is missing is a post-task
habit of judging packs that were really used, and enough of those judgments.
None were manufactured to move this forward. The next concrete step is to
record a `context feedback` judgment after each real task that consumed a
context pack, then rerun `eval-retrieval.py` once the configured minimum is
reached.

## Delivery order and completion gate

1. Deliver P1-A across mqobsidian/mq-agent/mq-hal and verify the real consumer.
2. Deliver P1-B through the existing append gate and verify retry/failure behavior.
3. Deliver P2-C using real task feedback, then reassess retrieval quality.

- [ ] Review a small implementation plan per slice with exact owner files, regression commands and recovery behavior before implementation.
- [ ] Record end-to-end evidence in the owning repos; run their existing public-safe, contract and regression gates.
- [ ] Confirm that current exports are consumable, transfer differences are resolved or explicitly explained, and feedback sufficiency is reported honestly.
- [ ] Update operator documentation and roadmap checkboxes only after the corresponding tests and consumer evidence pass; synchronize affected generated context views through their owner.
