from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "record-routing-outcome.py"
SPEC = importlib.util.spec_from_file_location("record_routing_outcome", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
writer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(writer)

# The contract itself, not a copy of it. An inline fixture here used to be a
# third source of truth and had silently drifted from the real schema.
CANONICAL_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "mq.model-route-outcome.v1.json"



def _outcome(**changes: object) -> dict[str, object]:
    result: dict[str, object] = {
        "schema": "mq.model-route-outcome.v1",
        "decision_id": "route-example-1",
        "task_class": "docs-review",
        "selected_route": "local-shadow",
        "local_model": "local-model",
        "authoritative_agent": "codex",
        "attempted": True,
        "model_output_received": True,
        "schema_valid": True,
        "verification": {
            "status": "PASS",
            "checks": ["candidate-schema", "task-class-match"],
        },
        "accepted_by_agent": False,
        "accepted_by_operator": False,
        "escalated": False,
        "escalation_reason": None,
        "recorded_at": "2026-08-04T12:00:00Z",
    }
    result.update(changes)
    return result


class RecordRoutingOutcomeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.schema = CANONICAL_SCHEMA
        self.input = self.root / "outcome.json"
        self.output = self.root / "routing" / "outcomes.jsonl"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def run_writer(self, outcome: dict[str, object], *extra: str) -> tuple[int, str, str]:
        self.input.write_text(json.dumps(outcome), encoding="utf-8")
        stdout = io.StringIO()
        stderr = io.StringIO()
        argv = [
            str(self.input),
            "--schema",
            str(self.schema),
            "--output",
            str(self.output),
            *extra,
        ]
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = writer.main(argv)
        return result, stdout.getvalue(), stderr.getvalue()

    def test_appends_exact_verified_outcome(self) -> None:
        result, output, _ = self.run_writer(_outcome())

        self.assertEqual(result, 0)
        rows = [json.loads(line) for line in self.output.read_text().splitlines()]
        self.assertEqual(rows, [_outcome()])
        self.assertIn("recorded", output)

    def test_the_default_schema_is_the_canonical_contract_in_this_repo(self) -> None:
        # Resolution used to walk to a sibling mq-agent checkout via MQ_AGENT_DIR,
        # so validation depended on a machine-local path and whichever revision
        # that checkout was on. The contract lives here now.
        self.assertEqual(writer.default_schema_path(), CANONICAL_SCHEMA)
        self.assertTrue(CANONICAL_SCHEMA.is_file())

    def test_public_example_matches_the_storage_contract(self) -> None:
        example = Path(__file__).resolve().parents[1] / "examples" / "model-route-outcome.example.json"
        validator = writer.load_validator(self.schema)

        validated = writer.validate_outcome(json.loads(example.read_text()), validator)

        self.assertEqual(validated["schema"], "mq.model-route-outcome.v1")
        self.assertNotIn("candidate", validated)
        self.assertNotIn("raw_model_output", validated)

    def test_identical_retry_is_idempotent(self) -> None:
        self.assertEqual(self.run_writer(_outcome())[0], 0)
        result, output, _ = self.run_writer(_outcome())

        self.assertEqual(result, 0)
        self.assertEqual(len(self.output.read_text().splitlines()), 1)
        self.assertIn("already recorded", output)

    def test_dry_run_validates_without_writing(self) -> None:
        result, output, _ = self.run_writer(_outcome(), "--dry-run")

        self.assertEqual(result, 0)
        self.assertFalse(self.output.exists())
        self.assertEqual(json.loads(output), _outcome())

    def test_failed_verification_is_preserved_as_negative_evidence(self) -> None:
        outcome = _outcome(
            schema_valid=False,
            verification={"status": "FAIL", "checks": []},
            escalated=True,
            escalation_reason="schema-invalid",
        )
        result, _, _ = self.run_writer(outcome)

        self.assertEqual(result, 0)
        stored = json.loads(self.output.read_text())
        self.assertEqual(stored["verification"]["status"], "FAIL")
        self.assertTrue(stored["escalated"])

    def test_non_pass_outcome_cannot_be_accepted(self) -> None:
        outcome = _outcome(
            schema_valid=False,
            verification={"status": "FAIL", "checks": []},
            accepted_by_agent=True,
            escalated=True,
            escalation_reason="schema-invalid",
        )
        result, _, error = self.run_writer(outcome)

        self.assertEqual(result, 2)
        self.assertIn("must not be accepted", error)

    def test_inconsistent_pass_outcome_is_rejected(self) -> None:
        result, _, error = self.run_writer(_outcome(schema_valid=False))

        self.assertEqual(result, 2)
        self.assertIn("schema_valid=true", error)

    def test_unknown_raw_output_field_is_rejected(self) -> None:
        result, _, error = self.run_writer(_outcome(raw_model_output="unsafe raw text"))

        self.assertEqual(result, 2)
        self.assertFalse(self.output.exists())
        self.assertIn("Additional properties", error)

    def test_sensitive_material_is_rejected(self) -> None:
        result, _, error = self.run_writer(_outcome(local_model="sk-example01234567890123456789"))

        self.assertEqual(result, 2)
        self.assertFalse(self.output.exists())
        self.assertIn("sensitive", error)

    def test_corrupt_existing_history_blocks_append(self) -> None:
        self.output.parent.mkdir(parents=True)
        self.output.write_text("not-json\n", encoding="utf-8")
        result, _, error = self.run_writer(_outcome())

        self.assertEqual(result, 2)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "not-json\n")
        self.assertIn("existing history", error)


if __name__ == "__main__":
    unittest.main()


class ExecutionCorrelationContractTests(unittest.TestCase):
    """ADR-010 D3: correlation is a separate field, never a redefinition.

    `mq.model-route-outcome.v1` and `mq.execution-outcome.v1` both carry a
    field named `run_id` meaning different things — this observation's identity
    here, the operator run's identity there. The cheap "fix" for correlation is
    to write the execution's id into the existing `run_id`; that would silently
    destroy duplicate detection while appearing to add correlation. These tests
    make that impossible to do by accident.

    Semantics, not wording: the descriptions may be rewritten freely.
    """

    def setUp(self) -> None:
        self.schema = json.loads(CANONICAL_SCHEMA.read_text(encoding="utf-8"))

    def test_run_id_and_execution_run_id_are_two_distinct_properties(self) -> None:
        properties = self.schema["properties"]

        self.assertIn("run_id", properties)
        self.assertIn("execution_run_id", properties)
        self.assertIsNot(properties["run_id"], properties["execution_run_id"])

    def test_correlation_is_optional(self) -> None:
        # A routing observation can occur outside any execution — `route shadow`
        # from the CLI. Requiring correlation would make those records invalid.
        self.assertNotIn("execution_run_id", self.schema["required"])

    def test_run_id_did_not_become_required_or_change_shape(self) -> None:
        # Pre-existing state, recorded so a later change is deliberate: the
        # emitter writes run_id on every record, but the contract has never
        # required it. D3 does not change that.
        self.assertNotIn("run_id", self.schema["required"])
        self.assertEqual(self.schema["properties"]["run_id"]["type"], "string")

    def test_a_record_carrying_correlation_validates(self) -> None:
        validator = writer.load_validator(CANONICAL_SCHEMA)

        validated = writer.validate_outcome(
            _outcome(run_id="obs-1", execution_run_id="exec-1"), validator
        )

        self.assertEqual(validated["run_id"], "obs-1")
        self.assertEqual(validated["execution_run_id"], "exec-1")

    def test_a_historical_record_without_correlation_stays_valid(self) -> None:
        # The 130 observations recorded before this field existed are not
        # backfilled. Absence means correlation was not recorded, not that the
        # observation is invalid.
        validator = writer.load_validator(CANONICAL_SCHEMA)

        validated = writer.validate_outcome(_outcome(run_id="obs-1"), validator)

        self.assertNotIn("execution_run_id", validated)


class ApplicationModeContractTests(unittest.TestCase):
    """ADR-010 D7: applied versus shadow is its own field, and readiness counts
    only `applied`.

    `approved-local` is deliberately not reused. It already exists as a
    `selected_route` value that `model_routing.py:817` reads as an unauthorized
    write, so loading a second meaning onto it would repeat the mistake D3's
    invariant guards against, one field over.

    Semantics, not wording.
    """

    def setUp(self) -> None:
        self.schema = json.loads(CANONICAL_SCHEMA.read_text(encoding="utf-8"))

    def test_application_distinguishes_advisory_shadow_and_applied(self) -> None:
        self.assertEqual(
            self.schema["properties"]["application"]["enum"],
            ["advisory", "shadow", "applied"],
        )

    def test_application_is_optional_so_older_observations_stay_valid(self) -> None:
        # The 130 observations recorded before this field are not backfilled.
        # Absent means the mode was not recorded — and since readiness counts an
        # explicit `applied` only, absence contributes nothing on its own.
        self.assertNotIn("application", self.schema["required"])

    def test_applied_is_not_expressed_through_selected_route(self) -> None:
        # `application` and `selected_route` answer different questions: which
        # route, and whether it governed anything.
        self.assertNotIn("applied", self.schema["properties"]["selected_route"]["enum"])
        self.assertIn("approved-local", self.schema["properties"]["selected_route"]["enum"])

    def test_each_application_mode_validates(self) -> None:
        validator = writer.load_validator(CANONICAL_SCHEMA)

        for mode in ("advisory", "shadow", "applied"):
            with self.subTest(mode=mode):
                validated = writer.validate_outcome(
                    _outcome(application=mode, execution_run_id="exec-1"), validator
                )
                self.assertEqual(validated["application"], mode)

    def test_an_unknown_application_mode_is_rejected(self) -> None:
        validator = writer.load_validator(CANONICAL_SCHEMA)

        with self.assertRaises(ValueError):
            writer.validate_outcome(_outcome(application="maybe"), validator)


class ExecutionRouteDeprecationTests(unittest.TestCase):
    """ADR-010 D6: `route` on the execution contract is deprecated, not removed.

    Its only writer filled it with the swarm's `config.name` — the same string
    the record already carries as `task_class`, which is the identity confusion
    D5 forbids. Deprecating is the honest move; removing it in v1 would
    invalidate records already written.
    """

    EXECUTION_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "mq.execution-outcome.v1.json"

    def setUp(self) -> None:
        self.schema = json.loads(self.EXECUTION_SCHEMA.read_text(encoding="utf-8"))

    def test_route_is_marked_deprecated(self) -> None:
        self.assertIs(self.schema["properties"]["route"].get("deprecated"), True)

    def test_route_is_still_accepted_so_existing_records_stay_valid(self) -> None:
        self.assertIn("route", self.schema["properties"])
        self.assertNotIn("route", self.schema["required"])


class RouteIdentityContractTests(unittest.TestCase):
    """ADR-010 D8: `selected_route` names the execution strategy, never the model.

    `route_readiness` counts distinct `selected_route` per routing task class, so
    what this field is allowed to mean decides what "two candidate routes"
    proves. A second local model would not register at all — `local_model` is a
    separate field and both observations still read `local-shadow` — and the
    tempting repair, writing `qwen-local` or `gpt-cloud` into the route, collapses
    route identity into model identity. These tests exist to make that collapse
    fail loudly rather than pass quietly.
    """

    def setUp(self) -> None:
        self.schema = json.loads(CANONICAL_SCHEMA.read_text(encoding="utf-8"))

    def test_a_deterministic_local_strategy_is_a_route(self) -> None:
        self.assertIn(
            "deterministic-local", self.schema["properties"]["selected_route"]["enum"]
        )

    def test_the_route_vocabulary_names_strategies_not_models(self) -> None:
        # Semantics, not wording: no route value may carry a model or vendor name.
        # Enumerating the forbidden shapes rather than the allowed ones is the
        # point — the failure mode is someone *adding* `qwen-local` later.
        routes = self.schema["properties"]["selected_route"]["enum"]
        for route in routes:
            with self.subTest(route=route):
                for model_word in ("qwen", "llama", "gpt", "claude", "mistral", "phi"):
                    self.assertNotIn(model_word, route.lower())

    def test_existing_route_values_are_untouched(self) -> None:
        # D8 adds a value. It reclassifies nothing, so every previously valid
        # observation stays valid without being rewritten.
        for route in ("local-shadow", "cloud-required", "approved-local"):
            with self.subTest(route=route):
                self.assertIn(route, self.schema["properties"]["selected_route"]["enum"])

    def test_a_strategy_that_runs_no_model_records_no_model(self) -> None:
        # `null`, never a placeholder string. A route with no model has no model
        # identity, and "deterministic" in `local_model` would put the strategy
        # name back into the field D8 just separated it from.
        validator = writer.load_validator(CANONICAL_SCHEMA)

        validated = writer.validate_outcome(
            _outcome(
                selected_route="deterministic-local",
                local_model=None,
                model_output_received=False,
                application="applied",
                execution_run_id="exec-1",
            ),
            validator,
        )

        self.assertEqual(validated["selected_route"], "deterministic-local")
        self.assertIsNone(validated["local_model"])

    def test_a_route_that_runs_no_model_passes_without_model_output(self) -> None:
        # The PASS invariant predates D8, when every route was a model call. A
        # deterministic strategy runs no model, so `model_output_received: false`
        # is the only truthful value on a PASS — and the gate must not read that
        # honesty as an inconsistency and refuse the record.
        validator = writer.load_validator(CANONICAL_SCHEMA)

        validated = writer.validate_outcome(
            _outcome(
                selected_route="deterministic-local",
                local_model=None,
                model_output_received=False,
                application="applied",
                execution_run_id="exec-1",
            ),
            validator,
        )

        self.assertFalse(validated["model_output_received"])

    def test_a_route_that_runs_no_model_cannot_claim_model_output(self) -> None:
        # The inverse, and the reason the invariant becomes route-aware rather
        # than simply weaker: a strategy defined as running no model inference
        # has no model output to have received.
        validator = writer.load_validator(CANONICAL_SCHEMA)

        with self.assertRaises(ValueError) as raised:
            writer.validate_outcome(
                _outcome(
                    selected_route="deterministic-local",
                    local_model=None,
                    model_output_received=True,
                ),
                validator,
            )

        self.assertIn("deterministic-local", str(raised.exception))

    def test_local_model_stays_required_so_its_absence_cannot_be_silent(self) -> None:
        # Nullable, not optional. A missing key would let a strategy leave the
        # question unanswered; `null` answers it.
        self.assertIn("local_model", self.schema["required"])
        self.assertEqual(self.schema["properties"]["local_model"]["type"], ["string", "null"])

    def test_an_unknown_route_is_rejected(self) -> None:
        validator = writer.load_validator(CANONICAL_SCHEMA)

        with self.assertRaises(ValueError):
            writer.validate_outcome(_outcome(selected_route="qwen-local"), validator)


class ContextIntegrityContractTests(unittest.TestCase):
    """Silent truncation has to be expressible, or it stays invisible.

    Measured on mq-agent 2026-09-01: `_ollama_generate` never sent
    `options.num_ctx`, so Ollama applied its 4096-token default to a ~19,000
    token prompt and processed 4098 of them. No error was raised. The candidate
    came back looking normal, and `evidence_grounding` then checked its citations
    against the *full* material — material the model had never seen.

    That is an integrity fault in the evidence chain, not a quality result, and
    the contract has to be able to say so. Recording it as `verification-failed`
    would claim the model read the material and cited it wrongly.
    """

    def setUp(self) -> None:
        self.schema = json.loads(CANONICAL_SCHEMA.read_text(encoding="utf-8"))

    def _reasons(self) -> list[str]:
        for branch in self.schema["properties"]["escalation_reason"]["oneOf"]:
            if "enum" in branch:
                return list(branch["enum"])
        raise AssertionError("escalation_reason has no enum branch")

    def test_refusal_and_discovery_are_separate_reasons(self) -> None:
        # Before inference versus after it. Collapsing them would lose whether
        # the preflight check is working.
        reasons = self._reasons()

        self.assertIn("context-window-exceeded", reasons)
        self.assertIn("context-truncated", reasons)

    def test_a_context_fault_is_not_model_unavailability(self) -> None:
        # The model was reachable and willing. The material did not fit.
        reasons = self._reasons()

        self.assertIn("model-unavailable", reasons)
        self.assertNotEqual("model-unavailable", "context-window-exceeded")

    def test_the_existing_reasons_are_untouched(self) -> None:
        for reason in (
            "model-unavailable",
            "schema-invalid",
            "verification-failed",
            "malformed-output",
            "policy-requires-cloud",
            "operator-required",
        ):
            with self.subTest(reason=reason):
                self.assertIn(reason, self._reasons())

    def test_null_stays_valid_so_a_clean_run_records_no_reason(self) -> None:
        validator = writer.load_validator(CANONICAL_SCHEMA)

        validated = writer.validate_outcome(_outcome(escalation_reason=None), validator)

        self.assertIsNone(validated["escalation_reason"])

    def test_each_context_reason_validates_on_a_real_record(self) -> None:
        validator = writer.load_validator(CANONICAL_SCHEMA)

        for reason in ("context-window-exceeded", "context-truncated"):
            with self.subTest(reason=reason):
                validated = writer.validate_outcome(
                    _outcome(
                        verification={"status": "FAIL", "checks": []},
                        escalated=True,
                        escalation_reason=reason,
                        application="applied",
                        execution_run_id="exec-1",
                    ),
                    validator,
                )
                self.assertEqual(validated["escalation_reason"], reason)

    def test_an_invented_context_reason_is_rejected(self) -> None:
        validator = writer.load_validator(CANONICAL_SCHEMA)

        with self.assertRaises(ValueError):
            writer.validate_outcome(
                _outcome(escalation_reason="context-too-big"), validator
            )


class GenerationTimeoutContractTests(unittest.TestCase):
    """A model that ran out of time is not a model that was not there.

    Measured on mq-agent 2026-09-04, from Ollama's own server log. Five real
    docs-review calls sent an identical prompt — 5299 prompt tokens, `num_ctx`
    12288, `qwen3:4b-instruct` on CPU at ~23-25 tok/s. Three finished in 41s,
    48s and 108s. Two were cut off by the client at exactly its 180s deadline,
    still generating, at `n_gen` 3786 and 3397:

        [GIN] 14:01:33 | 500 | 3m0s | POST "/api/generate"
        [GIN] 14:28:44 | 500 | 3m0s | POST "/api/generate"

    Both were recorded as `model-unavailable`. The backend was reached, accepted
    the request and produced thousands of tokens — every part of it was
    available. What ran out was the caller's patience.

    The distinction is not cosmetic. `model-unavailable` is what
    `ollama-unavailable-path-proven` counts, so a store full of timeouts claims
    a runtime failure path has been exercised when it never was, and route
    escalation statistics describe an unreachable model that was working the
    whole time.
    """

    def setUp(self) -> None:
        self.schema = json.loads(CANONICAL_SCHEMA.read_text(encoding="utf-8"))

    def _reasons(self) -> list[str]:
        for branch in self.schema["properties"]["escalation_reason"]["oneOf"]:
            if "enum" in branch:
                return list(branch["enum"])
        raise AssertionError("escalation_reason has no enum branch")

    def test_a_deadline_exceeded_mid_generation_has_its_own_reason(self) -> None:
        self.assertIn("generation-timeout", self._reasons())

    def test_generation_timeout_is_not_model_unavailability(self) -> None:
        # backend reached AND generation started AND client deadline exceeded
        #     => generation-timeout
        # backend unreachable OR the model cannot be invoked
        #     => model-unavailable
        reasons = self._reasons()

        self.assertIn("model-unavailable", reasons)
        self.assertIn("generation-timeout", reasons)
        self.assertNotEqual("model-unavailable", "generation-timeout")

    def test_the_contract_says_why_the_two_differ(self) -> None:
        # An enum value nobody can tell apart from its neighbour gets used
        # interchangeably. The description carries the rule, not just the word.
        description = self.schema["properties"]["escalation_reason"]["description"]

        self.assertIn("generation-timeout", description)

    def test_the_existing_reasons_are_untouched(self) -> None:
        for reason in (
            "model-unavailable",
            "schema-invalid",
            "verification-failed",
            "malformed-output",
            "policy-requires-cloud",
            "operator-required",
            "context-window-exceeded",
            "context-truncated",
        ):
            with self.subTest(reason=reason):
                self.assertIn(reason, self._reasons())


class BatchTransferTests(unittest.TestCase):
    """`--from-jsonl`: move a runtime store into durable history through the gate.

    Identity is `run_id` when the record carries one. Check is the default and
    writes nothing; `--apply` appends every new valid record in one write and
    records the attempt. Nothing that is not added is skipped silently.
    """

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.source = self.root / "runtime.jsonl"
        self.output = self.root / "routing" / "outcomes.jsonl"
        self.status = self.root / "routing" / "transfer-status.json"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def write_jsonl(self, path: Path, rows: list[object]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join((row if isinstance(row, str) else json.dumps(row)) + "\n" for row in rows),
            encoding="utf-8",
        )

    def transfer(self, *extra: str) -> tuple[int, dict[str, Any], str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["--from-jsonl", str(self.source), "--schema", str(CANONICAL_SCHEMA),
                "--output", str(self.output), "--status-file", str(self.status), "--json", *extra]
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = writer.main(argv)
        return result, json.loads(stdout.getvalue() or "{}"), stderr.getvalue()

    def history(self) -> list[dict[str, Any]]:
        if not self.output.exists():
            return []
        return [json.loads(line) for line in self.output.read_text().splitlines() if line.strip()]

    def test_check_reports_and_writes_nothing(self) -> None:
        self.write_jsonl(self.output, [_outcome(run_id="run-1")])
        self.write_jsonl(self.source, [_outcome(run_id="run-1"), _outcome(run_id="run-2")])
        before = self.output.read_bytes()
        result, report, _ = self.transfer()
        self.assertEqual(result, 0)
        self.assertEqual(report["mode"], "check")
        self.assertEqual(report["counts"], {
            "examined": 2, "added": 0, "already_present": 1, "rejected": 0, "conflicts": 0,
            "source_only": 1, "destination_only": 0,
        })
        self.assertEqual(self.output.read_bytes(), before)
        self.assertFalse(self.status.exists())

    def test_apply_adds_missing_records_and_a_rerun_adds_nothing(self) -> None:
        self.write_jsonl(self.output, [_outcome(run_id="run-1")])
        self.write_jsonl(self.source, [_outcome(run_id="run-1"), _outcome(run_id="run-2")])
        result, report, _ = self.transfer("--apply")
        self.assertEqual(result, 0)
        self.assertEqual(report["counts"]["added"], 1)
        self.assertEqual(report["counts"]["source_only"], 0)
        self.assertEqual([row["run_id"] for row in self.history()], ["run-1", "run-2"])

        again, rerun, _ = self.transfer("--apply")
        self.assertEqual(again, 0)
        self.assertEqual(rerun["counts"]["added"], 0)
        self.assertEqual(rerun["counts"]["already_present"], 2)
        self.assertEqual(len(self.history()), 2)

    def test_records_are_stored_exactly_as_the_single_record_gate_stores_them(self) -> None:
        record = _outcome(run_id="run-1")
        self.write_jsonl(self.source, [record])
        self.transfer("--apply")
        self.assertEqual(self.output.read_text(), writer.canonical(record) + "\n")

    def test_invalid_and_sensitive_records_are_rejected_visibly_while_valid_ones_land(self) -> None:
        self.write_jsonl(self.source, [
            _outcome(run_id="run-1"),
            "{not json",
            _outcome(run_id="run-3", raw_output="model text"),
            _outcome(run_id="run-4", decision_id="see /Users/someone/secret"),
        ])
        result, report, _ = self.transfer("--apply")
        self.assertEqual(result, 1)
        self.assertEqual(report["counts"]["added"], 1)
        self.assertEqual(report["counts"]["rejected"], 3)
        self.assertEqual([item["line"] for item in report["rejected"]], [2, 3, 4])
        self.assertTrue(all(item["reason"] for item in report["rejected"]))
        self.assertEqual([row["run_id"] for row in self.history()], ["run-1"])

    def test_a_conflicting_run_id_is_reported_and_never_appended(self) -> None:
        self.write_jsonl(self.output, [_outcome(run_id="run-1")])
        before = self.output.read_bytes()
        self.write_jsonl(self.source, [_outcome(run_id="run-1", accepted_by_agent=True)])
        result, report, _ = self.transfer("--apply")
        self.assertEqual(result, 1)
        self.assertEqual(report["counts"]["conflicts"], 1)
        self.assertEqual(report["conflicts"], [{"line": 1, "run_id": "run-1"}])
        self.assertEqual(self.output.read_bytes(), before)

    def test_a_source_that_repeats_a_run_id_with_other_content_is_a_conflict(self) -> None:
        self.write_jsonl(self.source, [_outcome(run_id="run-1"),
                                       _outcome(run_id="run-1", accepted_by_agent=True)])
        result, report, _ = self.transfer("--apply")
        self.assertEqual(result, 1)
        self.assertEqual(report["counts"]["added"], 1)
        self.assertEqual(report["counts"]["conflicts"], 1)
        self.assertEqual(len(self.history()), 1)

    def test_records_without_run_id_deduplicate_by_content(self) -> None:
        self.write_jsonl(self.output, [_outcome()])
        self.write_jsonl(self.source, [_outcome(), _outcome(decision_id="route-example-2")])
        result, report, _ = self.transfer("--apply")
        self.assertEqual(result, 0)
        self.assertEqual(report["counts"]["already_present"], 1)
        self.assertEqual(report["counts"]["added"], 1)

    def test_destination_only_records_are_counted(self) -> None:
        self.write_jsonl(self.output, [_outcome(run_id="run-1"), _outcome(run_id="vault-only")])
        self.write_jsonl(self.source, [_outcome(run_id="run-1")])
        _, report, _ = self.transfer()
        self.assertEqual(report["counts"]["destination_only"], 1)

    def test_corrupt_destination_aborts_with_nothing_written(self) -> None:
        self.write_jsonl(self.output, [_outcome(run_id="run-1"), "{torn"])
        before = self.output.read_bytes()
        self.write_jsonl(self.source, [_outcome(run_id="run-2")])
        result, report, err = self.transfer("--apply")
        self.assertEqual(result, 2)
        self.assertIn("line 2", report["error"])
        self.assertEqual(self.output.read_bytes(), before)
        record = json.loads(self.status.read_text())
        self.assertFalse(record["ok"])

    def test_source_and_destination_must_differ(self) -> None:
        self.write_jsonl(self.output, [_outcome(run_id="run-1")])
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = writer.main(["--from-jsonl", str(self.output), "--schema", str(CANONICAL_SCHEMA),
                                  "--output", str(self.output), "--json", "--apply"])
        self.assertEqual(result, 2)
        self.assertIn("same file", stdout.getvalue())

    def test_missing_source_fails_rather_than_reporting_synchronized(self) -> None:
        result, report, _ = self.transfer()
        self.assertEqual(result, 2)
        self.assertIn("source", report["error"])

    def test_an_interrupted_append_resumes_without_duplicates(self) -> None:
        # A crash after some records landed: the rerun adds only what is missing.
        self.write_jsonl(self.output, [_outcome(run_id="run-1")])
        self.write_jsonl(self.source, [_outcome(run_id=f"run-{n}") for n in (1, 2, 3)])
        result, report, _ = self.transfer("--apply")
        self.assertEqual(result, 0)
        self.assertEqual(report["counts"]["added"], 2)
        self.assertEqual([row["run_id"] for row in self.history()], ["run-1", "run-2", "run-3"])

    def test_apply_records_the_attempt_in_the_status_contract(self) -> None:
        from jsonschema import Draft202012Validator, FormatChecker

        self.write_jsonl(self.source, [_outcome(run_id="run-1"), "{bad"])
        self.transfer("--apply")
        record = json.loads(self.status.read_text())
        schema = json.loads(
            (CANONICAL_SCHEMA.parent / "routing-transfer-status.v1.json").read_text()
        )
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        self.assertEqual([e.message for e in validator.iter_errors(record)], [])
        self.assertFalse(record["ok"])
        self.assertEqual(record["counts"]["added"], 1)
        self.assertEqual(record["counts"]["rejected"], 1)
        # Machine-specific paths never enter the record.
        self.assertNotIn(str(self.root), json.dumps(record))
