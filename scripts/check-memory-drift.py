#!/usr/bin/env python3
"""Report hot.md and index.md notes that have fallen behind their repository.

`agent-views check` in mq-agent compares the compressed views with these notes.
If a note itself is old, that check stays green. Both are read here because the
view takes its state from hot.md but its priorities and risks from index.md.
Each note is compared with the source repo's default branch, as last fetched:

- STALE: the note never mentions the repo's current VERSION, or more than
  --max-commits commits landed after the note's `updated` date.
- UNKNOWN: something needed for the comparison is missing. Never read as current.
- CURRENT: neither signal fired. It does not mean the note is correct.

Read-only: it never fetches and never edits a note. It is not a CI or release
gate, because systems/ is gitignored and the source repos are local checkouts.

Exit: 0 nothing stale, 1 at least one stale note, 2 bad usage.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAX_COMMITS = 30
NOTES = ("hot.md", "index.md")


def _git(repo: Path, *args: str) -> str | None:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def _default_ref(repo: Path) -> str:
    """The remote default branch, so a checked-out topic branch is not measured."""
    return _git(repo, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD") or "HEAD"


def _updated(note: str) -> date | None:
    front = re.match(r"---\n(.*?)\n---", note, re.S)
    found = re.search(r"^updated:\s*[\"']?(\d{4}-\d{2}-\d{2})", front.group(1), re.M) if front else None
    try:
        return date.fromisoformat(found.group(1)) if found else None
    except ValueError:
        return None


def _mentions(note: str, version: str) -> bool:
    return re.search(rf"(?<![\d.]){re.escape(version)}(?!\.?\d)", note) is not None


def inspect(system: Path, note_name: str, repos_root: Path, max_commits: int) -> dict[str, Any]:
    row: dict[str, Any] = {
        "system": system.name, "note": note_name, "status": "UNKNOWN", "version": None,
        "updated": None, "commits_since": None, "reasons": [],
    }
    unknown: list[str] = []
    stale: list[str] = []
    row["reasons"] = unknown

    path = system / note_name
    if not path.is_file():
        unknown.append(f"no {note_name}")
        return row
    note = path.read_text(encoding="utf-8")
    updated = _updated(note)
    if updated:
        row["updated"] = updated.isoformat()
    else:
        unknown.append("no valid `updated` date")

    repo = repos_root / system.name
    if not (repo / ".git").exists():
        unknown.append("no local checkout of the repo")
        return row
    ref = _default_ref(repo)

    version = _git(repo, "show", f"{ref}:VERSION")
    if not version:
        unknown.append(f"no VERSION on {ref}")
    else:
        row["version"] = version
        if not _mentions(note, version):
            stale.append(f"does not mention current version {version}")

    if updated:
        # A bare date means that day at the current time of day, so state it.
        count = _git(repo, "rev-list", "--count", "--first-parent", f"--since={updated}T23:59:59", ref)
        if count is None:
            unknown.append(f"cannot count commits on {ref}")
        else:
            row["commits_since"] = int(count)
            if int(count) > max_commits:
                stale.append(f"{count} commits since {updated} (limit {max_commits})")

    if stale:
        row["status"], row["reasons"] = "STALE", stale
    elif not unknown:
        row["status"] = "CURRENT"
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--vault", type=Path, default=Path(os.environ.get("MQ_OBSIDIAN_DIR", ROOT)))
    parser.add_argument("--repos-root", type=Path, help="Folder holding the repos. Default: the vault's parent.")
    parser.add_argument("--max-commits", type=int, default=DEFAULT_MAX_COMMITS)
    parser.add_argument("--json", action="store_true", help="Emit JSON.")
    args = parser.parse_args(argv)

    vault = args.vault.expanduser().resolve()
    if not (vault / "systems").is_dir():
        parser.error("the vault has no systems/ directory")
    if args.max_commits < 0:
        parser.error("--max-commits must not be negative")
    repos_root = args.repos_root.expanduser().resolve() if args.repos_root else vault.parent

    rows = [
        inspect(path, note_name, repos_root, args.max_commits)
        for path in sorted((vault / "systems").iterdir())
        if path.is_dir()
        for note_name in NOTES
    ]
    if args.json:
        print(json.dumps({"max_commits": args.max_commits, "notes": rows}, indent=2))
    else:
        for row in rows:
            detail = "; ".join(row["reasons"]) or f"{row['commits_since']} commits since {row['updated']}"
            print(f"{row['status']:<8} {row['system']:<18} {row['note']:<9} {detail}")
        counts = {name: sum(row["status"] == name for row in rows) for name in ("STALE", "UNKNOWN", "CURRENT")}
        print(", ".join(f"{number} {name.lower()}" for name, number in counts.items()))
    return 1 if any(row["status"] == "STALE" for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
