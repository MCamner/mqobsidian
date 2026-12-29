"""Contract tests for the hot.md and index.md versus source-repo drift check."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check-memory-drift.py"


def git(repo: Path, *args: str, date: str = "2026-01-01T12:00:00+00:00") -> None:
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date,
        "GIT_AUTHOR_NAME": "Fixture", "GIT_COMMITTER_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


class MemoryDriftTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "systems").mkdir(parents=True)

    def note(self, name: str, file: str, body: str, updated: str | None = "2026-02-01") -> None:
        folder = self.vault / "systems" / name
        folder.mkdir(exist_ok=True)
        stamp = f"updated: {updated}\n" if updated else ""
        (folder / file).write_text(f"---\nsystem: {name}\n{stamp}---\n\n{body}\n", encoding="utf-8")

    def hot(self, name: str, body: str, updated: str | None = "2026-02-01") -> None:
        self.note(name, "hot.md", body, updated)

    def repo(self, name: str, version: str | None = "1.4.0", later: int = 0) -> Path:
        repo = self.root / name
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        if version:
            (repo / "VERSION").write_text(f"{version}\n", encoding="utf-8")
            git(repo, "add", ".")
        git(repo, "commit", "-q", "--allow-empty", "-m", "base")
        for number in range(later):
            git(repo, "commit", "-q", "--allow-empty", "-m", f"c{number}", date="2026-03-01T12:00:00+00:00")
        return repo

    def run_check(self, *args: str) -> tuple[int, dict[str, dict], str]:
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--vault", str(self.vault), "--repos-root", str(self.root), "--json", *args],
            capture_output=True, text=True,
        )
        notes = json.loads(done.stdout)["notes"] if done.stdout else []
        self.index = {row["system"]: row for row in notes if row["note"] == "index.md"}
        rows = {row["system"]: row for row in notes if row["note"] == "hot.md"}
        return done.returncode, rows, done.stdout + done.stderr

    def test_current_version_and_few_commits_is_current(self) -> None:
        self.hot("alpha", "Released v1.4.0.")
        self.repo("alpha", later=2)
        code, rows, _ = self.run_check()
        self.assertEqual((code, rows["alpha"]["status"]), (0, "CURRENT"))
        self.assertEqual(rows["alpha"]["commits_since"], 2)

    def test_missing_current_version_is_stale(self) -> None:
        self.hot("alpha", "Released v1.3.0.")
        self.repo("alpha")
        code, rows, _ = self.run_check()
        self.assertEqual((code, rows["alpha"]["status"]), (1, "STALE"))
        self.assertIn("1.4.0", " ".join(rows["alpha"]["reasons"]))

    def test_a_longer_version_does_not_count_as_a_mention(self) -> None:
        for name, text in (("alpha", "v1.4.01"), ("beta", "11.4.0"), ("gamma", "1.4.0.2")):
            self.hot(name, text)
            self.repo(name)
        _, rows, _ = self.run_check()
        self.assertEqual({row["status"] for row in rows.values()}, {"STALE"})

    def test_many_commits_are_stale_even_when_the_version_matches(self) -> None:
        self.hot("alpha", "Released v1.4.0.")
        self.repo("alpha", later=4)
        self.assertEqual(self.run_check("--max-commits", "4")[0], 0)
        code, rows, _ = self.run_check("--max-commits", "3")
        self.assertEqual((code, rows["alpha"]["status"]), (1, "STALE"))

    def test_commits_on_the_update_day_do_not_count(self) -> None:
        self.hot("alpha", "Released v1.4.0.", updated="2026-03-01")
        self.repo("alpha", later=5)
        self.assertEqual(self.run_check()[1]["alpha"]["commits_since"], 0)

    def test_origin_default_branch_wins_over_the_checked_out_branch(self) -> None:
        upstream = self.repo("upstream", version="2.0.0")
        subprocess.run(["git", "clone", "-q", str(upstream), str(self.root / "alpha")], check=True, capture_output=True)
        clone = self.root / "alpha"
        git(clone, "switch", "-q", "-c", "topic")
        (clone / "VERSION").write_text("9.9.9\n", encoding="utf-8")
        git(clone, "commit", "-q", "-am", "topic work")
        self.hot("alpha", "Released v2.0.0.")
        code, rows, _ = self.run_check()
        self.assertEqual((code, rows["alpha"]["version"]), (0, "2.0.0"))

    def test_what_cannot_be_compared_is_unknown_not_current(self) -> None:
        self.hot("no-repo", "v1.4.0")
        self.hot("no-date", "v1.4.0", updated=None)
        self.repo("no-date")
        self.hot("bad-date", "v1.4.0", updated="soon")
        self.repo("bad-date")
        self.hot("no-version", "v1.4.0")
        self.repo("no-version", version=None)
        (self.vault / "systems" / "no-hot").mkdir()
        code, rows, _ = self.run_check()
        self.assertEqual(code, 0)
        self.assertEqual(len(rows), 5)
        self.assertEqual({row["status"] for row in rows.values()}, {"UNKNOWN"})
        self.assertTrue(all(row["reasons"] for row in rows.values()))

    def test_a_stale_index_is_reported_beside_a_current_hot(self) -> None:
        self.hot("alpha", "Released v1.4.0.")
        self.note("alpha", "index.md", "Released v1.3.0.")
        self.repo("alpha")
        code, rows, _ = self.run_check()
        self.assertEqual((code, rows["alpha"]["status"], self.index["alpha"]["status"]), (1, "CURRENT", "STALE"))

    def test_each_note_is_counted_from_its_own_date(self) -> None:
        self.hot("alpha", "Released v1.4.0.", updated="2026-03-01")
        self.note("alpha", "index.md", "Released v1.4.0.", updated="2026-02-01")
        self.repo("alpha", later=3)
        code, rows, _ = self.run_check("--max-commits", "2")
        self.assertEqual((rows["alpha"]["commits_since"], self.index["alpha"]["commits_since"]), (0, 3))
        self.assertEqual((code, self.index["alpha"]["status"]), (1, "STALE"))

    def test_a_missing_index_is_unknown(self) -> None:
        self.hot("alpha", "Released v1.4.0.")
        self.repo("alpha")
        code, _, _ = self.run_check()
        self.assertEqual((code, self.index["alpha"]["status"]), (0, "UNKNOWN"))
        self.assertEqual(self.index["alpha"]["reasons"], ["no index.md"])

    def test_a_proven_stale_reason_beats_a_missing_date(self) -> None:
        self.hot("alpha", "Released v1.3.0.", updated=None)
        self.repo("alpha")
        self.assertEqual(self.run_check()[1]["alpha"]["status"], "STALE")

    def test_output_names_no_local_paths_and_notes_stay_untouched(self) -> None:
        self.hot("alpha", "Released v1.3.0.")
        self.repo("alpha")
        note = self.vault / "systems" / "alpha" / "hot.md"
        before = note.read_bytes()
        self.assertNotIn(str(self.root), self.run_check()[2])
        self.assertEqual(note.read_bytes(), before)

    def test_a_vault_without_systems_is_a_usage_error(self) -> None:
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--vault", str(self.root / "nowhere")], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
