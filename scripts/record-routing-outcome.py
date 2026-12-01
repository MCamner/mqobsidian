#!/usr/bin/env python3
"""Persist one contract-validated mq-agent routing outcome in durable memory."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = Path(os.environ.get("MQ_OBSIDIAN_DIR", ROOT)) / "routing" / "outcomes.jsonl"
SENSITIVE_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]+"),
    re.compile(r"(?i)(?:api[_-]?key|token|secret|password)\s*[:=]"),
    re.compile(r"(?:^|\s)/Users/[^\s]+"),
    re.compile(r"(?:^|\s)[A-Za-z]:\\Users\\[^\s]+"),
)


def default_schema_path() -> Path:
    """Resolve the canonical routing-outcome contract.

    The contract lives here, in this repo. It used to be resolved from a
    sibling mq-agent checkout via `MQ_AGENT_DIR`, which made validation depend
    on a machine-local path and on whichever revision that checkout happened to
    be on. mq-agent now vendors this file and a gate there proves the copy
    matches (mq-agent #216).
    """
    explicit = os.environ.get("MQ_AGENT_ROUTE_OUTCOME_SCHEMA")
    if explicit:
        return Path(explicit).expanduser()
    return ROOT / "schemas" / "mq.model-route-outcome.v1.json"


def load_json(path: Path | None) -> Any:
    if path is None:
        return json.load(sys.stdin)
    return json.loads(path.read_text(encoding="utf-8"))


def load_validator(path: Path) -> Draft202012Validator:
    if not path.is_file():
        raise ValueError(f"mq-agent outcome schema not found: {path}")
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid mq-agent outcome schema: {exc}") from exc
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def validate_outcome(data: Any, validator: Draft202012Validator) -> dict[str, Any]:
    errors = sorted(validator.iter_errors(data), key=lambda error: list(error.absolute_path))
    if errors:
        details = "; ".join(error.message for error in errors[:3])
        raise ValueError(f"outcome does not match mq-agent schema: {details}")
    if not isinstance(data, dict):
        raise ValueError("outcome must be a JSON object")

    verification = data["verification"]
    # A route is an execution strategy, not a model (ADR-010 D8), and
    # `deterministic-local` is defined as local execution with no model
    # inference at all. Such a run has no model output to receive, whatever its
    # verification status — so the claim is refused in both directions rather
    # than only relaxed: the invariant below predates D8 and would otherwise
    # reject the only truthful record a deterministic route can write.
    runs_a_model = data["selected_route"] != "deterministic-local"
    if not runs_a_model and data["model_output_received"] is not False:
        raise ValueError(
            "deterministic-local runs no model inference, so it cannot have "
            "received model output"
        )
    if verification["status"] == "PASS":
        if not verification["checks"]:
            raise ValueError("PASS outcome must name at least one deterministic check")
        required_true = ["attempted", "schema_valid"]
        if runs_a_model:
            required_true.append("model_output_received")
        for field in required_true:
            if data[field] is not True:
                raise ValueError(f"PASS outcome requires {field}=true")
        if data["escalated"] is not False or data["escalation_reason"] is not None:
            raise ValueError("PASS outcome must not also be escalated")
    else:
        if data["escalated"] is not True or data["escalation_reason"] is None:
            raise ValueError("non-PASS outcome must preserve its escalation")
        if data["accepted_by_agent"] or data["accepted_by_operator"]:
            raise ValueError("non-PASS outcome must not be accepted")

    for text in _strings(data):
        if any(pattern.search(text) for pattern in SENSITIVE_PATTERNS):
            raise ValueError("outcome contains sensitive or machine-specific material")
    return data


def canonical(record: dict[str, Any]) -> str:
    return json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def append_verified(
    record: dict[str, Any],
    path: Path,
    validator: Draft202012Validator,
) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    wanted = canonical(record)
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
                validate_outcome(existing, validator)
            except (json.JSONDecodeError, ValueError) as exc:
                raise ValueError(f"existing history line {number} is invalid: {exc}") from exc
            if canonical(existing) == wanted:
                return False
        handle.seek(0, os.SEEK_END)
        handle.write(wanted + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return True


TRANSFER_SOURCE_ID = "mqobsidian-routing-transfer"


class TransferAborted(ValueError):
    """The transfer could not run at all; nothing was written."""


def _identity(record: dict[str, Any]) -> tuple[str, str]:
    """`run_id` when present; a record without one is identified by its content."""
    run_id = record.get("run_id")
    if isinstance(run_id, str) and run_id:
        return ("run_id", run_id)
    return ("content", canonical(record))


def _read_history(handle: Any, validator: Draft202012Validator) -> dict[tuple[str, str], str]:
    history: dict[tuple[str, str], str] = {}
    handle.seek(0)
    for number, line in enumerate(handle, 1):
        if not line.strip():
            continue
        try:
            existing = validate_outcome(json.loads(line), validator)
        except (json.JSONDecodeError, ValueError) as exc:
            raise TransferAborted(f"existing history line {number} is invalid: {exc}") from exc
        history[_identity(existing)] = canonical(existing)
    return history


def transfer(source: Path, output: Path, validator: Draft202012Validator, *, apply: bool) -> dict[str, Any]:
    """Compare a runtime outcome store with durable history; with `apply`, append what is missing.

    Every source line goes through the same gate as a single record. A record is
    added only when its identity is new. The same identity with different content
    is a conflict and is never appended. All new records land in one locked,
    fsynced write, so an interrupted run leaves whole records and resumes cleanly.
    """
    if source.resolve() == output.resolve():
        raise TransferAborted("source and destination are the same file")
    if not source.is_file():
        raise TransferAborted(f"source store not found: {source.name}")
    try:
        source_lines = source.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise TransferAborted(f"source store unreadable: {exc}") from exc

    if apply:
        output.parent.mkdir(parents=True, exist_ok=True)
    mode = "a+" if apply else "r"
    if not apply and not output.exists():
        handle = None
    else:
        handle = output.open(mode, encoding="utf-8")
    try:
        if handle is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX if apply else fcntl.LOCK_SH)
            history = _read_history(handle, validator)
        else:
            history = {}

        pending: dict[tuple[str, str], str] = {}
        seen: set[tuple[str, str]] = set()
        rejected: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        examined = already = 0
        for number, line in enumerate(source_lines, 1):
            if not line.strip():
                continue
            examined += 1
            try:
                record = validate_outcome(json.loads(line), validator)
            except json.JSONDecodeError as exc:
                rejected.append({"line": number, "run_id": None, "reason": f"not JSON: {exc.msg}"})
                continue
            except ValueError as exc:
                run_id = None
                try:
                    run_id = json.loads(line).get("run_id")
                except (json.JSONDecodeError, AttributeError):
                    pass
                rejected.append({"line": number, "run_id": run_id if isinstance(run_id, str) else None,
                                 "reason": str(exc)})
                continue
            key, text = _identity(record), canonical(record)
            seen.add(key)
            known = history.get(key, pending.get(key))
            if known is None:
                pending[key] = text
            elif known == text:
                already += 1
            else:
                conflicts.append({"line": number, "run_id": key[1] if key[0] == "run_id" else None})

        if apply and pending and handle is not None:
            handle.seek(0, os.SEEK_END)
            handle.write("".join(text + "\n" for text in pending.values()))
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        if handle is not None:
            handle.close()

    added = len(pending) if apply else 0
    counts = {
        "examined": examined,
        "added": added,
        "already_present": already,
        "rejected": len(rejected),
        "conflicts": len(conflicts),
        "source_only": 0 if apply else len(pending),
        "destination_only": sum(1 for key in history if key not in seen),
    }
    return {
        "mode": "applied" if apply else "check",
        "ok": not rejected and not conflicts,
        "counts": counts,
        "rejected": rejected,
        "conflicts": conflicts,
        "error": None,
    }


def _write_transfer_status(path: Path, report: dict[str, Any]) -> None:
    from datetime import datetime, timezone

    record = {
        "schema": "routing-transfer-status.v1",
        "source": TRANSFER_SOURCE_ID,
        "attempted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ok": report["ok"],
        "counts": report["counts"],
        "error": report["error"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def run_transfer(args: argparse.Namespace) -> int:
    report: dict[str, Any]
    try:
        validator = load_validator(args.schema.expanduser())
        report = transfer(args.from_jsonl.expanduser(), args.output.expanduser(), validator,
                          apply=args.apply)
    except (TransferAborted, ValueError, OSError) as exc:
        report = {"mode": "applied" if args.apply else "check", "ok": False, "counts": None,
                  "rejected": [], "conflicts": [], "error": str(exc)}
    status_file = (args.status_file or args.output.expanduser().parent / "transfer-status.json")
    same_file = report["error"] == "source and destination are the same file"
    if args.apply and not same_file:
        _write_transfer_status(status_file.expanduser(), report)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        if report["error"]:
            print(f"transfer {report['mode']}: ABORTED — {report['error']}")
        else:
            counts = report["counts"]
            print(f"transfer {report['mode']}: {'ok' if report['ok'] else 'FAILED'}")
            for key, value in counts.items():
                print(f"  {key:<17} {value}")
            for item in report["rejected"]:
                print(f"  rejected line {item['line']}: {item['reason']}")
            for item in report["conflicts"]:
                print(f"  conflict line {item['line']}: run_id {item['run_id']}")
    if report["error"]:
        return 2
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Validate one mq.model-route-outcome.v1 record against mq-agent's "
            "authoritative schema and append only contract-validated, public-safe evidence."
        )
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        help="outcome JSON file; omit to read one JSON object from stdin",
    )
    parser.add_argument("--schema", type=Path, default=default_schema_path())
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--from-jsonl", type=Path, default=None, metavar="SRC",
        help="transfer every record in a JSONL outcome store (check unless --apply)",
    )
    parser.add_argument("--apply", action="store_true",
                        help="with --from-jsonl: append missing records and record the attempt")
    parser.add_argument("--json", action="store_true", help="with --from-jsonl: JSON report")
    parser.add_argument("--status-file", type=Path, default=None, help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.from_jsonl is not None:
        if args.input is not None or args.dry_run:
            print("--from-jsonl takes no input file and no --dry-run (check is the default)",
                  file=sys.stderr)
            return 2
        return run_transfer(args)
    try:
        validator = load_validator(args.schema.expanduser())
        record = validate_outcome(load_json(args.input), validator)
        if args.dry_run:
            print(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        appended = append_verified(record, args.output.expanduser(), validator)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"invalid routing outcome: {exc}", file=sys.stderr)
        return 2

    if appended:
        print(f"recorded routing outcome: {record['decision_id']}")
    else:
        print(f"already recorded: {record['decision_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
