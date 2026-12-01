"""`routing-transfer-status.v1`: the recorded outcome of the last outcome transfer."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas" / "routing-transfer-status.v1.json").read_text())
EXAMPLE = json.loads((ROOT / "examples" / "routing-transfer-status.example.json").read_text())


def _errors(document: dict) -> list[str]:
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    return [error.message for error in validator.iter_errors(document)]


class RoutingTransferStatusContractTests(unittest.TestCase):
    def test_example_validates(self) -> None:
        self.assertEqual(_errors(EXAMPLE), [])

    def test_ok_cannot_coexist_with_rejections_or_conflicts(self) -> None:
        for key in ("rejected", "conflicts"):
            bad = copy.deepcopy(EXAMPLE)
            bad["ok"] = True
            bad["error"] = None
            bad["counts"] = {**bad["counts"], "rejected": 0, "conflicts": 0, key: 1}
            self.assertTrue(_errors(bad), key)

    def test_a_failure_without_counts_must_say_why(self) -> None:
        bad = copy.deepcopy(EXAMPLE)
        bad["ok"] = False
        bad["counts"] = None
        bad["error"] = None
        self.assertTrue(_errors(bad))

    def test_a_failure_must_name_an_error_a_rejection_or_a_conflict(self) -> None:
        bad = copy.deepcopy(EXAMPLE)
        bad["counts"] = {**bad["counts"], "rejected": 0, "conflicts": 0}
        bad["error"] = None
        self.assertTrue(_errors(bad))

    def test_unknown_fields_are_rejected(self) -> None:
        extra = copy.deepcopy(EXAMPLE)
        extra["source_path"] = "/somewhere"
        self.assertTrue(_errors(extra))


if __name__ == "__main__":
    unittest.main()
