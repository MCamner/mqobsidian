"""check-ruff-pinned.sh finds the pinned ruff in the repo's own venv.

The script only looked on PATH. The pin is installed in .venv, so the gate
passed in an activated shell and failed with "ruff is not installed" when a
tool ran it without activating the venv, which is how mq-agent's release-check
runs every repo's gate.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check-ruff-pinned.sh"


def _fake_ruff(path: Path, version: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/usr/bin/env bash\n"
        f'if [[ "$1" == "--version" ]]; then echo "ruff {version}"; exit 0; fi\n'
        'echo "linted"\n'
    )
    path.chmod(0o755)


class CheckRuffPinnedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        (self.repo / "scripts").mkdir()
        shutil.copy(SCRIPT, self.repo / "scripts" / SCRIPT.name)
        (self.repo / "requirements-dev.txt").write_text("ruff==0.16.4\n")
        self.path_dir = self.repo / "path-bin"
        self.path_dir.mkdir()

    def _run(self) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, PATH=f"{self.path_dir}:/usr/bin:/bin")
        return subprocess.run(
            ["bash", str(self.repo / "scripts" / SCRIPT.name)],
            capture_output=True, text=True, env=env, check=False,
        )

    def test_uses_the_pinned_ruff_in_the_repo_venv(self) -> None:
        _fake_ruff(self.repo / ".venv" / "bin" / "ruff", "0.16.4")

        result = self._run()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("linted", result.stdout)

    def test_the_repo_venv_wins_over_another_ruff_on_path(self) -> None:
        _fake_ruff(self.repo / ".venv" / "bin" / "ruff", "0.16.4")
        _fake_ruff(self.path_dir / "ruff", "0.9.0")

        self.assertEqual(self._run().returncode, 0)

    def test_a_venv_ruff_of_another_version_still_fails(self) -> None:
        _fake_ruff(self.repo / ".venv" / "bin" / "ruff", "0.9.0")

        result = self._run()

        self.assertEqual(result.returncode, 1)
        self.assertIn("pins 0.16.4", result.stderr)

    def test_without_a_venv_ruff_on_path_is_used(self) -> None:
        # CI installs the pin into the runner's Python, not into .venv.
        _fake_ruff(self.path_dir / "ruff", "0.16.4")

        self.assertEqual(self._run().returncode, 0)


if __name__ == "__main__":
    unittest.main()
