# mqobsidian Memory Model

This repo models MQ memory as structured, reviewable layers. It owns 33
contracts, each declared in `.mq/repo-contract.json` and backed by a
`schemas/<name>.v1.json` file. Consumer repos may validate against these shapes
but must not redefine them locally.

## Records vs manifests

Per DEC-002, two layers are kept distinct:

* **records / events** — source evidence and history. Consumers do not rebuild
  current truth from these.
* **manifests / views** — the current-truth surfaces, answering "what is true
  right now?" as a read, not a computation.

## Records and events

| Contract | Purpose |
| --- | --- |
| `memory-observation.v1` | One evidence-bearing observation a repo emits when it notices a potentially reusable pattern. A proposal, not a memory. Producers: all MQ repos. |
| `memory-score.v1` | Current ranking and promotion tier of one memory. `mqobsidian` is the sole producer. |
| `promotion-event.v1` | Audit-trail event recorded when a memory changes tier. `mqobsidian` is the sole producer. |
| `memory-query.v1` | A repo asking `mqobsidian` for relevant memory before or during a task. Read-only. Optional `repositories` widens one query across the stack; `repository` stays the asking repo. |
| `workflow-observation.v1` | One sanitized workflow-run observation. `mqobsidian` owns the vocabulary; `mq-agent` emits records. |
| `feedback-signal.v1` | One pack-usage feedback event. Kept separate from promotion. |
| `mq.execution-outcome.v1` | One observed MQ execution result, including route/model/context provenance, latency, fallback and retries. Observation only; never changes routing. |
| `mq.model-route-outcome.v1` | The verified outcome of one routing decision: whether the selected route was attempted, returned output, validated, and was accepted or escalated. Producer: `mq-agent`; the schema is canonical here. Correlates to an execution via `execution_run_id`. |
| `mq.semantic-refresh.v1` | One observed semantic-memory refresh for a logical repo artifact. Producer: `mq-agent`; the schema is canonical here. Refresh is latest-only, freshness is tied to source revision, and legacy stores may exist only as non-authoritative retrieval state. |
| `mq.eval-suite.v1` | A versioned set of synthetic benchmark cases, each bound to an exact repository commit, an input hash, an answer key hash and a verifier. Answer keys are written by a human or a script, never by the agent under test. Planned producer: mq-eval (incubating in `mq-agent`). |
| `mq.eval-result.v1` | One benchmark run of one suite case: suite hash, target, configuration, verifier, runtime fingerprint, run status, verification and comparability as separate facts, and measurements that are absent with a reason rather than zero. Never a production outcome and never written as `mq.execution-outcome.v1`. |
| `decision-record.v1` | Architectural decisions and durable boundaries. |
| `learn-record.v1` | Verified patterns, lessons, and reusable fixes. |
| `repo-review.v1` | Sanitized repository review outputs worth keeping as reusable context. |
| `stack-truth.v1` | Current or recent stack status snapshots. |
| `endpoint-truth.v1` | Enterprise endpoint or UMS readiness snapshots. |

For `mq.semantic-refresh.v1`, physical retention and retrieval authority are deliberately separate. Git is the history for generated symbol-memory artifacts; stale generations or legacy-store copies may remain during migration, but they must not participate as authoritative retrieval state. Destructive cleanup remains an explicit operation.

## Current-truth surfaces

| Contract | Purpose |
| --- | --- |
| `truth-export-index.v1` | The single canonical entry point consumers read first. |
| `status-manifest.v1` | Canonical current-status surface for the MQ stack. |
| `inbox-manifest.v1` | Exported view of the promotion inbox: observed but not yet promoted. |
| `memory-score-manifest.v1` | Complete score records keyed by `memory_id`. |
| `memory-evidence-manifest.v1` | Sanitized evidence records keyed by exact evidence ref. |
| `promotion-policy.v1` | Versioned promotion weights and thresholds. |
| `export-refresh-status.v1` | Recorded outcome of the last explicit export refresh (local state, not a surface). |
| `routing-transfer-status.v1` | Recorded outcome of the last applied routing-outcome transfer (local state, not a surface). |
| `views-manifest.v1` | Vault views consumers resolve to open a file or folder. |
| `repo-memory-index.v1` | Per-repo memory index keyed by repo. |

Materialized manifests live under the consumer's local vault root and are
gitignored; only the schema and a public-safe example are tracked (ADR-006).
See `docs/TRUTH_SURFACES.md` for the surface boundary and freshness markers.

## Context contracts

| Contract | Purpose |
| --- | --- |
| `context-pack.v1` | Small task-scoped context bundles for Codex and Claude Code. |
| `context-selection-vocabulary.v1` | The words that mark a task source-heavy, and the CodeGraph query bound. Owned here, applied by mq-agent (DEC-005). |
| `context-budget.v1` | Line budgets for generated `.mq/context` files and the order they render. Owned here, consumed by mq-agent context export. |
| `context-card.v1` | Compact per-repo card feeding pack generation. |
| `notebook-pack.v1` | Deterministic, provenance-bearing source set for optional external synthesis. |
| `notebook-corpus-index.v1` | Metadata-only contract for the disposable local index of the external Drive-backed NotebookLM corpus; source roles and opaque provider identity are preserved without storing file bodies. |

## CodeGraph metadata

| Contract | Purpose |
| --- | --- |
| `codegraph-contract-map.v1` | Cross-repo contract map. |
| `codegraph-measurement.v1` | CodeGraph discovery measurement records. |

CodeGraph output is metadata, not truth evidence, and never feeds promotion
(ADR-009).

## Rules

* Every stored artifact should have a schema name and timestamp.
* Facts should be separated from interpretation and recommendation.
* Sensitive details must be removed or replaced before export.
* Runtime truth stays in the source repo or tool; mqobsidian stores the memory
  of it, not ownership of it.
* Root instruction files should stay short; deeper context belongs in reusable
  cards or task packs.

## Lifecycle

```text
raw signal
-> memory-observation.v1
-> memory-score.v1
-> promotion-event.v1 audit when tier changes
-> promoted memory reused as future context
```

The promotion axis is frozen: `observed -> candidate -> promoted -> deprecated
-> archived`, with the verbs `promote / reject / defer / rollback / deprecate`.
Scoring and promotion are applied through a local-only memory CLI that is not
part of the published repository surface.

## Skill selection

`skill-selection-vocabulary.v1`, `mq.skill-profile.v1`, and `mq.skill-route.v1`
define declarative skill routing contracts; mq-agent executes selection.
See [skill selection](skill-selection.md).
