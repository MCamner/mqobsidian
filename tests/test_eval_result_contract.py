"""`mq.eval-result.v1`: one benchmark run of one case, with its provenance.

Run status, verification and comparability are separate facts. A run that
timed out or failed, and an answer key that could not be used, never yield
PASS. A measurement that was not taken is absent with a reason, never zero.
Benchmark results are not production outcomes (`mq.execution-outcome.v1`).
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas" / "mq.eval-result.v1.json").read_text())
EXAMPLE = json.loads((ROOT / "examples" / "eval-result.example.json").read_text())


def _errors(document: dict) -> list[str]:
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    return [error.message for error in validator.iter_errors(document)]


def _unavailable(document: dict, reason: str, *, run_status: str = "completed") -> dict:
    document["run"]["status"] = run_status
    document["verification"] = {"status": "UNAVAILABLE", "reason": reason}
    document["comparability"] = {"valid": False, "blocked_reasons": [reason]}
    return document


class EvalResultContractTests(unittest.TestCase):
    def test_schema_is_valid(self) -> None:
        Draft202012Validator.check_schema(SCHEMA)

    def test_example_validates(self) -> None:
        self.assertEqual(_errors(EXAMPLE), [])

    def test_an_unknown_contract_version_is_rejected(self) -> None:
        for name in ("mq.eval-result.v2", "mq.execution-outcome.v1", "eval-result.v1"):
            bad = copy.deepcopy(EXAMPLE)
            bad["schema"] = name
            self.assertTrue(_errors(bad), name)

    def test_a_revision_that_is_not_an_exact_commit_is_rejected(self) -> None:
        for commit in ("b278bc5", "main", "HEAD", ""):
            bad = copy.deepcopy(EXAMPLE)
            bad["target"]["commit"] = commit
            self.assertTrue(_errors(bad), commit)

    def test_missing_provenance_is_rejected(self) -> None:
        for field in (
            "suite",
            "case_id",
            "target",
            "answer_key_sha256",
            "configuration",
            "verifier",
            "runtime_fingerprint",
            "run",
            "recorded_at",
        ):
            bad = copy.deepcopy(EXAMPLE)
            del bad[field]
            self.assertTrue(_errors(bad), field)
        for parent, field in (
            ("suite", "suite_sha256"),
            ("suite", "suite_version"),
            ("target", "input_sha256"),
            ("configuration", "config_sha256"),
            ("run", "started_at"),
            ("run", "finished_at"),
        ):
            bad = copy.deepcopy(EXAMPLE)
            del bad[parent][field]
            self.assertTrue(_errors(bad), (parent, field))

    def test_the_runtime_fingerprint_cannot_claim_more_than_it_carries(self) -> None:
        bad = copy.deepcopy(EXAMPLE)
        bad["runtime_fingerprint"]["commit"] = None
        self.assertTrue(_errors(bad))  # still "verified"
        ok = copy.deepcopy(EXAMPLE)
        ok["runtime_fingerprint"] = {
            "component": "mq-agent", "version": None, "commit": None,
            "identity_quality": "unknown",
        }
        self.assertEqual(_errors(ok), [])

    def test_a_run_that_did_not_complete_is_never_pass_or_fail(self) -> None:
        for run_status in ("timeout", "error"):
            for verdict in ("PASS", "FAIL"):
                bad = copy.deepcopy(EXAMPLE)
                bad["run"]["status"] = run_status
                bad["verification"] = {"status": verdict, "reason": None}
                self.assertTrue(_errors(bad), (run_status, verdict))
            ok = _unavailable(copy.deepcopy(EXAMPLE), "run_incomplete", run_status=run_status)
            self.assertEqual(_errors(ok), [], run_status)

    def test_an_invalid_answer_key_is_never_pass(self) -> None:
        bad = copy.deepcopy(EXAMPLE)
        bad["verification"] = {"status": "PASS", "reason": "invalid_answer_key"}
        self.assertTrue(_errors(bad))
        ok = _unavailable(copy.deepcopy(EXAMPLE), "invalid_answer_key")
        self.assertEqual(_errors(ok), [])

    def test_an_unverified_result_must_say_why(self) -> None:
        for status in ("UNAVAILABLE", "SKIPPED"):
            bad = _unavailable(copy.deepcopy(EXAMPLE), "verifier_error")
            bad["verification"] = {"status": status, "reason": None}
            self.assertTrue(_errors(bad), status)
        bad = _unavailable(copy.deepcopy(EXAMPLE), "verifier_error")
        bad["verification"]["reason"] = "free text is not a reason code"
        self.assertTrue(_errors(bad))

    def test_comparability_is_blocked_exactly_when_reasons_are_given(self) -> None:
        bad = copy.deepcopy(EXAMPLE)
        bad["comparability"] = {"valid": True, "blocked_reasons": ["config_changed"]}
        self.assertTrue(_errors(bad))
        bad = copy.deepcopy(EXAMPLE)
        bad["comparability"] = {"valid": False, "blocked_reasons": []}
        self.assertTrue(_errors(bad))

    def test_an_unverified_result_is_not_comparable(self) -> None:
        bad = _unavailable(copy.deepcopy(EXAMPLE), "verifier_error")
        bad["comparability"] = {"valid": True, "blocked_reasons": []}
        self.assertTrue(_errors(bad))

    def test_an_unavailable_measurement_is_absent_with_a_reason_never_zero(self) -> None:
        for value, reason in ((0, "not_reported_by_runtime"), (None, None), (0, None)):
            bad = copy.deepcopy(EXAMPLE)
            bad["measurements"][1].update(value=value, reason=reason)
            self.assertTrue(_errors(bad), (value, reason))
        bad = copy.deepcopy(EXAMPLE)
        bad["measurements"][0].update(value=None)
        self.assertTrue(_errors(bad))  # "measured" with no value

    def test_limitations_are_required(self) -> None:
        bad = copy.deepcopy(EXAMPLE)
        bad["limitations"] = []
        self.assertTrue(_errors(bad))

    def test_unknown_fields_are_rejected(self) -> None:
        for field, value in (("score", 0.9), ("production_outcome", True)):
            bad = copy.deepcopy(EXAMPLE)
            bad[field] = value
            self.assertTrue(_errors(bad), field)


if __name__ == "__main__":
    unittest.main()
