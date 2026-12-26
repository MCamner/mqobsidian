---
name: mq-verify-runtime
description: Verifies a change in an MQ repo (mq-agent, mq-hal, mq-mcp, mq-image-analyze, mq-ums, repo-signal, mqobsidian, macos-scripts) by running the program and reading what it does, instead of rerunning tests. Use when asked to verify that a change really works, before committing non-trivial code, or when a fix needs before-and-after evidence. Not for running test suites, release gates or stack health checks.
---

# MQ Verify Runtime

Run the changed program the way its user does and capture what it shows. Tests
are CI's evidence. They cannot show what nobody thought to test.

Report only. Fix a fault only when the task includes fixing.

## 1. Find the change

```bash
git status -sb
git log --oneline origin/main..HEAD
git diff origin/main --stat      # committed and uncommitted, not untracked
```

The diff decides what to verify. A description that disagrees with it is a
finding. If nothing can be run, such as docs or tests only, report SKIP with the
reason and stop.

Follow an internal function to the command, tool or screen that calls it. Do not
import and call it directly.

## 2. Run this checkout, not an installed copy

`mq-agent` and `repo-signal` on `PATH` can be installed copies that do not
contain the change. Start from the repo with the command below.

If the repo has a skill named `verifier-*` for the surface, follow that instead.

| Repo | Start from the repo root | Harmless first input |
| --- | --- | --- |
| macos-scripts | `./bin/mqlaunch` | skill `verifier-mq-terminal` |
| mq-agent CLI | `uv run --no-sync mq-agent` | `--help` |
| mq-agent TUI | `uv run --no-sync mq-agent tui` in tmux | `q` quits |
| mq-hal | `./bin/mq-hal` | `--raw-intent --no-ai "show git status in mq-agent"` |
| repo-signal | `./bin/repo-signal` | `--help` |
| mq-image-analyze | `uv run --no-sync mq-image` | `--help` |
| mq-mcp | MCP probe, below | `check_port` with `{"port": 1}` |
| mq-ums | own port, below | `GET /health` |
| mqobsidian | the changed script | write to a temporary directory |

`--no-sync` keeps `uv` from changing the environment, which a running service
may share. If a dependency is missing, say so instead of syncing silently.

### MCP servers

`scripts/mcp-probe.py`, next to this file, starts a private server over stdio.
The running service and its port are not touched. It shows the code in the
checkout, not what the service has loaded.

```bash
PROBE=<path-to-this-skill>/scripts/mcp-probe.py

# mq-mcp, from its mq-mcp/ subdirectory
uv run --no-sync python "$PROBE" --call check_port '{"port": 1}' -- python server.py

# mq-image-analyze, from the repo root; without --call it lists the tools
uv run --no-sync python "$PROBE" -- mq-image mcp
```

Many mq-mcp tools write files, open programs or change the system. Read the
tool's entry in `docs/tool_contracts.json` before calling it.

### mq-ums

Use a separate port and blank the connection settings, so the local `.env` cannot
point the test at a real server:

```bash
env MQ_UMS_HOST= MQ_UMS_CRED_PATH= MQ_UMS_API_KEY= MQ_UMS_HTTP_PORT=18787 \
  node server/src/index.js & UMS_PID=$!
sleep 2
curl -s localhost:18787/health   # umsHostConfigured must be false
kill "$UMS_PID"
```

Stop if `umsHostConfigured` is true. Send commands only with `"dryRun": true`.

### Terminal programs

Use a private tmux server, so the operator's sessions are not touched:

```bash
t() { command tmux -L mq-verify -f /dev/null "$@"; }
t new-session -d -s app -x 120 -y 40 '<command>; echo EXIT=$?; sleep 300'
t capture-pane -p -t app         # add -e for colour codes
t kill-server                    # when done
```

Agent shells may set `NO_COLOR=1`; start with `env -u NO_COLOR` to check colours.
Codex's `workspace-write` sandbox blocks the tmux socket and `codex exec` cannot
ask for permission, so use an interactive session.

## 3. Try to break it

Do at least one probe next to the change:

* **CLI:** missing or misspelled argument, empty value, output through a pipe,
  the exit code. For `--json`, parse stdout; warnings belong on stderr.
* **MCP:** wrong type, missing field, unknown tool.
* **HTTP:** empty body, wrong method, missing key.
* **Terminal:** small window, Ctrl-C, a filter on a shortened value.
* **Files:** run it twice, then with an old or damaged file.

For before and after, run the old version from `git archive origin/main`
extracted to a temporary directory, with the same input.

## 4. Stay safe

Without explicit approval, never run a path that deletes, publishes, pushes,
sends, rotates keys, restarts a service, calls a paid API or reaches a real UMS
server. Use a dry run or a temporary directory, and name what was not tested.

Stop only processes this run started. Compare `git status --short` before and
after.

## 5. Report

1. **Verdict**
   * PASS: it ran and did what the diff intends.
   * FAIL: it did not, it broke something else, or the output is ambiguous.
   * BLOCKED: the changed code could not be reached. Say where it stopped.
   * SKIP: there is nothing to run.
2. **Claim:** what the change should do.
3. **Steps:** each action and the output that proves it. Mark the probes and any
   step that used made-up data.
4. **Findings:** surprises, older faults, and what was not tested.

Remove tokens, private paths and host names from output that will be shared.

## Known case

A dashboard fix shortened long times in a table. All 195 Python tests passed.
Typing `12:00` in the filter gave no rows, because the filter searched the
shortened text. The fix was changed before it was committed.
