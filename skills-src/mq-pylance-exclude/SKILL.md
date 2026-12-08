---
name: mq-pylance-exclude
description: Set python.analysis.exclude in a workspace's .vscode/settings.json when Pylance warns "found a large number of source files" or is slow because venvs, runtime copies, model folders or evidence dumps sit inside the workspace. Counts .py files per folder, excludes the ones that are not the project's own code, keeps Pylance's default excludes and proves how many files remain. Not for mypy or ruff configuration, and not for fixing individual Pylance diagnostics.
---

# MQ Pylance exclude

Narrows what Pylance analyses to the project's own code, without changing
import resolution.

## 1. Find where the files are

```bash
cd <workspace>
for d in */; do echo "$(find "$d" -name '*.py' 2>/dev/null | wc -l) $d"; done | sort -rn
```

Drill into the large ones one level down (`*/*/`). Done when you can name
each folder holding thousands of files and say what it is: a venv, a
vendored app, a runtime copy, a cache or test evidence.

Check whether the project's code imports from those folders
(`grep -rn import <src>/*.py`). Excluding a folder does not stop Pylance
resolving imports into it, and packages in the selected interpreter's venv
are found either way. Excluding only hides the folder's own problems and
stops it being indexed as workspace code.

## 2. Write the setting

Read `.vscode/settings.json` first and add one key; touch nothing else.

```json
"python.analysis.exclude": [
  "**/node_modules",
  "**/__pycache__",
  "**/.*",
  "<big folder>",
  "<big folder>"
]
```

A custom list replaces Pylance's defaults, so the first three entries
must stay. Paths are relative to the workspace root. Do not exclude a
folder the user edits Python in (source, scripts and tests stay in).

## 3. Verify

```bash
python3 -m json.tool .vscode/settings.json >/dev/null && echo ok
find . -name '*.py' -not -path './<big folder>/*' ... \
  -not -path '*/.*/*' -not -path '*/__pycache__/*' -not -path '*/node_modules/*' \
  2>/dev/null | wc -l
```

Done when the JSON is valid and the remaining count is the project's own
code (hundreds, not tens of thousands). The editor effect is confirmed
only after *Developer: Reload Window*, when the warning should not come
back; say so if you could not see it.

## 4. Report and commit

Report the before/after counts and the excluded folders with what each is.
Commit only when asked, following the repository's own commit and push
routine.

## Known case

A workspace holding a vendored image app with its own venv, a runtime copy,
test evidence and a `tmp` folder with venvs and a uv cache had about 58 000
`.py` files. After the exclude 146 remained, all the project's own code. The
interpreter still pointed into the vendored venv, so imports resolved.
