"""
executor.py — Takes a proposed tool call, sends it through the permission
layer, executes it if approved, and logs every action (approved or not)
for the history/undo view.
"""

import json
from datetime import datetime
from pathlib import Path

from .tools import TOOL_REGISTRY
from .undo import capture_before, record_success
from .path_policy import AccessPolicy, PathDenied, prepare_paths, safe_path
from .state import STATE_DIR
from .validation import ArgumentValidationError, validate_arguments
from .permissions import confirm, PermissionDenied, describe_plan

LOG_PATH = STATE_DIR / "history.jsonl"


def _log(entry: dict) -> None:
    try:
        path = safe_path(LOG_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        with safe_path(path).open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except (OSError, ValueError) as exc:
        print(f"Warning: action history could not be written: {exc}")


def execute_tool_call(name: str, args: object) -> dict:
    """
    Execute a single proposed tool call after passing it through the
    permission layer. Returns a dict describing the outcome — this is what
    gets sent back to Claude as the tool_result.
    """
    if not isinstance(name, str) or name not in TOOL_REGISTRY:
        return {"error": f"Unknown tool '{name}' — refusing to execute."}

    entry = TOOL_REGISTRY[name]
    try:
        args = validate_arguments(name, args, entry["input_schema"])
    except ArgumentValidationError as e:
        _log({
            "timestamp": datetime.now().isoformat(),
            "action": name,
            "status": "invalid_arguments",
            "error": str(e),
        })
        return {"error": f"Invalid arguments for {name}: {e}"}

    try:
        args = prepare_paths(name, args, AccessPolicy.load())
    except (PathDenied, OSError) as e:
        _log({"timestamp": datetime.now().isoformat(), "action": name,
              "status": "blocked_path", "reason": str(e)})
        return {"error": f"Path blocked: {e}"}

    tier = entry["tier"]
    plan_desc = describe_plan(name, args)

    try:
        approved = confirm(name, args, tier)
    except PermissionDenied as e:
        _log({
            "timestamp": datetime.now().isoformat(),
            "action": plan_desc,
            "status": "blocked",
            "reason": str(e),
        })
        return {"error": str(e)}

    if not approved:
        _log({
            "timestamp": datetime.now().isoformat(),
            "action": plan_desc,
            "status": "declined_by_user",
        })
        return {"error": "User declined this action."}

    try:
        # Recheck after waiting for user confirmation.
        args = prepare_paths(name, args, AccessPolicy.load())
        snapshot = capture_before(name, args)
        result = entry["fn"](**args)
        undo_id = None
        undo_warning = None
        if snapshot is not None:
            try:
                undo_id = record_success(name, snapshot, result)
            except (OSError, ValueError, RuntimeError, TypeError) as exc:
                undo_warning = f"Action succeeded, but undo is unavailable: {exc}"
        _log({
            "timestamp": datetime.now().isoformat(),
            "action": plan_desc,
            "status": "executed",
            "result": str(result),
            "undo_id": undo_id,
            "undo_warning": undo_warning,
        })
        if undo_id:
            return {"result": f"{result}\nUndo ID: {undo_id}", "undo_id": undo_id}
        if undo_warning:
            return {"result": f"{result}\n{undo_warning}"}
        return {"result": result}
    except Exception as e:
        _log({
            "timestamp": datetime.now().isoformat(),
            "action": plan_desc,
            "status": "error",
            "error": str(e),
        })
        return {"error": f"Execution failed: {e}"}


def print_history(limit: int = 20) -> None:
    """Print the most recent N logged actions."""
    if not LOG_PATH.exists():
        print("No history yet.")
        return
    try:
        lines = safe_path(LOG_PATH).read_text(encoding="utf-8").strip().splitlines()[-limit:]
    except (OSError, ValueError) as exc:
        print(f"History unavailable: {exc}")
        return
    for line in lines:
        try:
            entry = json.loads(line)
            print(f"[{entry['timestamp']}] {entry['status']:>16} — {entry['action']}")
        except (ValueError, TypeError, KeyError):
            print("Skipped invalid history entry.")
