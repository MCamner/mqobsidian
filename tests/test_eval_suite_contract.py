"""`mq.eval-suite.v1`: versioned benchmark cases bound to exact inputs.

A suite pins every case to a repository revision, an input hash, an answer
key hash and a verifier. Checks that need more than one document (unique
case ids, a result's commit matching its case) belong to the consumer.
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas" / "mq.eval-suite.v1.json").read_text())
EXAMPLE = json.loads((ROOT / "examples" / "eval-suite.example.json").read_text())


def _errors(document: dict) -> list[str]:
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    return [error.message for error in validator.iter_errors(document)]


def _case(document: dict) -> dict:
    return document["cases"][0]


class EvalSuiteContractTests(unittest.TestCase):
    def test_schema_is_valid(self) -> None:
        Draft202012Validator.check_schema(SCHEMA)

    def test_example_validates(self) -> None:
        self.assertEqual(_errors(EXAMPLE), [])

    def test_an_unknown_contract_version_is_rejected(self) -> None:
        for name in ("mq.eval-suite.v2", "mq.eval-suite.v0", "eval-suite.v1"):
            bad = copy.deepcopy(EXAMPLE)
            bad["schema"] = name
            self.assertTrue(_errors(bad), name)

    def test_a_revision_that_is_not_an_exact_commit_is_rejected(self) -> None:
        # A short SHA can become ambiguous; a branch name moves.
        for commit in ("b278bc5", "main", "B278BC52EA8961D21FBA8517CF7475EEC9FA3241", ""):
            bad = copy.deepcopy(EXAMPLE)
            _case(bad)["target"]["commit"] = commit
            self.assertTrue(_errors(bad), commit)

    def test_missing_provenance_is_rejected(self) -> None:
        for path in (
            ("target", "commit"),
            ("target", "input_sha256"),
            ("target", "repo"),
            ("answer_key", "sha256"),
            ("answer_key", "author"),
            ("verifier", "version"),
        ):
            bad = copy.deepcopy(EXAMPLE)
            del _case(bad)[path[0]][path[1]]
            self.assertTrue(_errors(bad), path)
        for field in ("target", "answer_key", "verifier", "timeout_seconds"):
            bad = copy.deepcopy(EXAMPLE)
            del _case(bad)[field]
            self.assertTrue(_errors(bad), field)

    def test_a_suite_without_version_or_cases_is_rejected(self) -> None:
        for field in ("suite_id", "suite_version", "cases"):
            bad = copy.deepcopy(EXAMPLE)
            del bad[field]
            self.assertTrue(_errors(bad), field)
        bad = copy.deepcopy(EXAMPLE)
        bad["cases"] = []
        self.assertTrue(_errors(bad))

    def test_an_agent_authored_answer_key_is_rejected(self) -> None:
        # The agent under test never writes its own answer key.
        bad = copy.deepcopy(EXAMPLE)
        _case(bad)["answer_key"]["author"]["kind"] = "agent"
        self.assertTrue(_errors(bad))

    def test_a_negative_control_is_a_case_kind(self) -> None:
        kinds = {case["kind"] for case in EXAMPLE["cases"]}
        self.assertEqual(kinds, {"positive", "negative_control"})
        bad = copy.deepcopy(EXAMPLE)
        _case(bad)["kind"] = "control"
        self.assertTrue(_errors(bad))

    def test_unknown_fields_are_rejected(self) -> None:
        bad = copy.deepcopy(EXAMPLE)
        bad["score"] = 0.9
        self.assertTrue(_errors(bad))
        bad = copy.deepcopy(EXAMPLE)
        _case(bad)["expected_answer"] = "inline answers do not belong in the suite"
        self.assertTrue(_errors(bad))


if __name__ == "__main__":
    unittest.main()
