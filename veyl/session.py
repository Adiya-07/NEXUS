"""Bounded, in-memory context derived only from verified executor outcomes."""
import re
from pathlib import Path

from .executor import execute_tool_call
from .path_policy import AccessPolicy, PathDenied
from .undo import undo_action, _load, _validate, _fingerprint

REFERENCE = re.compile(r"^(?:it|that file|this file|that|this)$", re.I)
UNDO_REQUEST = re.compile(r"^(?:(?:yo|bro|bruh|please|hey)[ ,]+)*(?:undo(?: (?:that|it|that shit|the last action|my last action|what we just did|what i just did|what you just did|the last thing we did))?|put it back|revert (?:that|it|the last action))(?: (?:please|real quick|now))?[.!]?$", re.I)


class SessionContext:
    def __init__(self, executor=None):
        self.executor = execute_tool_call if executor is None else executor
        self.clear()

    def clear(self):
        self.path = None
        self.fingerprint = None
        self.undo_id = None

    def execute(self, name, args):
        """Track the last successful single-file mutation; never parse model prose."""
        # Failed writes must not leave a stale action eligible for implicit undo.
        if name not in {"list_directory", "search_files"}:
            self.clear()
        outcome = self.executor(name, args)
        if "error" not in outcome and name in {"rename_file", "move_file", "copy_file"}:
            undo_id = outcome.get("undo_id")
            if isinstance(undo_id, str):
                try:
                    data = _load(undo_id)
                    if data["action"] != name or data["state"] != "ready":
                        raise PathDenied("Unexpected undo record.")
                    self.path = Path(data["destination"])
                    self.fingerprint = data["fingerprint"]
                    self.undo_id = undo_id
                except (OSError, ValueError, RuntimeError, TypeError):
                    self.clear()
        if "error" not in outcome and name == "create_file":
            try:
                self.path = AccessPolicy.load().check(outcome["result"])
                self.fingerprint = _fingerprint(self.path)
            except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                self.clear()
        return outcome

    def resolve(self, write=False):
        if self.path is None:
            raise PathDenied("No unambiguous file in this session. Specify a filename.")
        try:
            path = AccessPolicy.load().check(self.path, write=write)
            if _fingerprint(path) != self.fingerprint:
                raise PathDenied("The referenced file changed; specify it again.")
            return path
        except (OSError, ValueError, RuntimeError, TypeError):
            self.clear()
            raise

    def location(self):
        return f"Current file: {self.resolve()}"

    def undo_latest(self, show=print):
        if not self.undo_id:
            return "No reversible action in this session. Use undo list and an explicit ID."
        undo_id = self.undo_id
        try:
            data = _load(undo_id)
            _validate(data)
            self.resolve(write=True)
            # An explicit, narrowly recognized user undo request is authorization.
            result = undo_action(undo_id, show=show, require_confirmation=False)
            self.clear()
            # Only re-establish a reference after verified completion.
            if _load(undo_id)["state"] == "done":
                source = AccessPolicy.load().check(data["source"])
                self.path = source
                self.fingerprint = _fingerprint(source)
            return result
        except (OSError, ValueError, RuntimeError, TypeError):
            self.clear()
            raise

    def handle(self, text, show=print):
        raw = " ".join(text.lower().split())
        command = raw.rstrip("?! .")
        if command in {"forget that", "clear context", "forget context"}:
            self.clear()
            return "Session context cleared."
        if UNDO_REQUEST.fullmatch(raw) and not raw.endswith("?"):
            try:
                return self.undo_latest(show=show)
            except (OSError, ValueError, RuntimeError, TypeError) as exc:
                return f"Undo refused or failed: {exc}"
        if command in {"where is it", "where is it now", "where is that file", "where is it?"}:
            try:
                return self.location()
            except (OSError, ValueError, RuntimeError, TypeError) as exc:
                return f"Cannot resolve reference: {exc}"
        return None
