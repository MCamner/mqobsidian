"""check-codegraph-stack.sh does not call a stale or outdated index current.

`--coverage` read only `reindexRecommended`, so an index with unindexed changes
was reported as up to date. `codegraph status --strict` has the opposite gap: it
passes an index built by an older extraction version. The script needs both.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check-codegraph-stack.sh"

FAKE_CODEGRAPH = """#!/usr/bin/env bash
case "$*" in
  version) echo "1.6.7" ;;
  "status --json") cat "$FAKE_STATUS" ;;
  "status --strict") echo "status report"; exit "$FAKE_STRICT_EXIT" ;;
  *) echo "unexpected call: $*" >&2; exit 64 ;;
esac
"""


def _status(**index: object) -> dict:
    return {
        "initialized": True,
        "pendingChanges": {"added": 0, "modified": 0, "removed": 0},
        "rebuildInProgress": False,
        "index": {"state": "complete", "reindexRecommended": False, **index},
    }


class CheckCodegraphStackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        repo = self.home / "mqobsidian"
        (repo / ".git").mkdir(parents=True)
        (repo / ".codegraph").mkdir()
        (repo / ".gitignore").write_text(".codegraph/\n")
        fake = self.home / "bin" / "codegraph"
        fake.parent.mkdir()
        fake.write_text(FAKE_CODEGRAPH)
        fake.chmod(0o755)

    def _run(self, status: dict, *args: str, strict_exit: int = 0) -> str:
        status_file = self.home / "status.json"
        status_file.write_text(json.dumps(status))
        result = subprocess.run(
            ["bash", str(SCRIPT), *args],
            env={
                **os.environ,
                "HOME": str(self.home),
                "PATH": f"{self.home / 'bin'}:{os.environ['PATH']}",
                "FAKE_STATUS": str(status_file),
                "FAKE_STRICT_EXIT": str(strict_exit),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def _up_to_date(self, status: dict) -> bool:
        repos = json.loads(self._run(status, "--coverage"))["repos"]
        return next(r for r in repos if r["repo"] == "mqobsidian")["index_up_to_date"]

    def test_coverage_accepts_a_current_index(self) -> None:
        self.assertIs(self._up_to_date(_status()), True)

    def test_coverage_rejects_pending_changes(self) -> None:
        for kind in ("added", "modified", "removed"):
            with self.subTest(kind=kind):
                status = _status()
                status["pendingChanges"][kind] = 1
                self.assertIs(self._up_to_date(status), False)

    def test_coverage_rejects_an_outdated_or_unfinished_index(self) -> None:
        self.assertIs(self._up_to_date(_status(reindexRecommended=True)), False)
        self.assertIs(self._up_to_date(_status(state="partial")), False)
        self.assertIs(self._up_to_date({**_status(), "rebuildInProgress": True}), False)

    def test_coverage_does_not_assume_current_when_fields_are_missing(self) -> None:
        status = _status()
        del status["pendingChanges"]
        self.assertIs(self._up_to_date(status), False)

    def test_report_is_quiet_for_a_current_index(self) -> None:
        self.assertNotIn("WARN", self._run(_status()))

    def test_report_warns_when_strict_status_fails(self) -> None:
        output = self._run(_status(), strict_exit=1)
        self.assertIn("status report", output)
        self.assertIn("WARN: codegraph status --strict failed", output)

    def test_report_warns_about_an_outdated_index_that_strict_accepts(self) -> None:
        self.assertIn("WARN: reindex recommended", self._run(_status(reindexRecommended=True)))


if __name__ == "__main__":
    unittest.main()
