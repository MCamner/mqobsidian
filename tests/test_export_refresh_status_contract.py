"""`export-refresh-status.v1`: the recorded outcome of the last export refresh."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas" / "export-refresh-status.v1.json").read_text())
EXAMPLE = json.loads((ROOT / "examples" / "export-refresh-status.example.json").read_text())


def _errors(document: dict) -> list[str]:
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    return [error.message for error in validator.iter_errors(document)]


class ExportRefreshStatusContractTests(unittest.TestCase):
    def test_example_validates(self) -> None:
        self.assertEqual(_errors(EXAMPLE), [])

    def test_failure_must_name_its_problems(self) -> None:
        failed = copy.deepcopy(EXAMPLE)
        failed["ok"] = False
        failed["problems"] = []
        self.assertTrue(_errors(failed))

    def test_success_must_not_carry_problems(self) -> None:
        succeeded = copy.deepcopy(EXAMPLE)
        succeeded["ok"] = True
        succeeded["problems"] = ["leftover"]
        self.assertTrue(_errors(succeeded))

    def test_success_must_name_the_published_bundle(self) -> None:
        succeeded = copy.deepcopy(EXAMPLE)
        succeeded["ok"] = True
        succeeded["problems"] = []
        succeeded["bundle_generated_at"] = None
        self.assertTrue(_errors(succeeded))

    def test_unknown_fields_are_rejected(self) -> None:
        extra = copy.deepcopy(EXAMPLE)
        extra["touched_timestamps"] = True
        self.assertTrue(_errors(extra))


if __name__ == "__main__":
    unittest.main()
