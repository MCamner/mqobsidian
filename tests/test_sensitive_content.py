"""Regression tests for the public-safe content scanner."""
from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_sensitive_content", ROOT / "scripts" / "check-sensitive-content.py"
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class SensitiveContentTests(unittest.TestCase):
    def scan(self, text: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "docs" / "sample.md").write_text(text, encoding="utf-8")
            output = io.StringIO()
            with patch.object(MODULE, "ROOT", root), redirect_stdout(output):
                result = MODULE.main()
            return result, output.getvalue()

    def test_sensitive_markers_fail_and_name_the_file(self) -> None:
        samples = [
            "api_key = EXAMPLE_NOT_A_REAL_SECRET",
            "TOKEN: EXAMPLE_NOT_A_REAL_SECRET",
            "password\t= EXAMPLE_NOT_A_REAL_SECRET",
            "Authorization: Bearer EXAMPLE_NOT_A_REAL_TOKEN",
            "authorization: bearer\tEXAMPLE_NOT_A_REAL_TOKEN",
            "Address: 192.0.2.1",
            "sk-" + "x" * 24,
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                result, output = self.scan(sample)
                self.assertEqual(result, 1, output)
                self.assertIn("docs/sample.md", output)
                self.assertNotIn(sample, output)

    def test_normal_documentation_passes(self) -> None:
        result, output = self.scan(
            "# Security\nKeep API keys, tokens and passwords out of published notes.\n"
        )
        self.assertEqual(result, 0, output)
        self.assertIn("no obvious sensitive content detected", output)


if __name__ == "__main__":
    unittest.main()
