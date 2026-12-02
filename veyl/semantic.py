"""Interpret model-proposed intents without trusting model-generated paths."""
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from .path_policy import AccessPolicy, DEFAULT_WORKSPACE, PathDenied
from .executor import execute_tool_call
from .language import _ABSOLUTE, _resolve

READ_COMMANDS = {"recycle_bin": "recycle bin", "undo_history": "undo list",
                 "permissions": "permissions", "history": "history"}
FIELDS = {"rename": ("target", "destination"), "move": ("target", "destination"),
          "copy": ("target", "destination"), "delete": ("target",),
          "list": ("target",), "locate": ("target",), "create_file": ("target",), "create_folder": ("target",),
          "search": ("target", "destination")}
INTENTS = set(FIELDS) | set(READ_COMMANDS) | {"clarify"}
NEGATION = re.compile(r"\b(?:don't|do not|dont|never|cancel|stop|instead of|not)\b", re.I)
BULK = re.compile(r"^(?:all|everything|anything|them|files|folders|every file|those files|these files|both files|all files|all of them|both)$", re.I)
REFERENCE = re.compile(r"^(?:it|that file|this file|that|this)$", re.I)
PROMPT = """Classify the latest user request. Return only a JSON object with exactly
three string fields: intent, target, destination. Intent must be one of:
rename, move, copy, delete, list, locate, create_file, create_folder, search, recycle_bin,
undo_history, permissions, history, clarify.
For file/folder references and new names copy the exact words from the user;
For a pronoun such as it or that file, copy that literal reference as target.
Python will resolve it if a verified session file exists.
never generate paths, expand home directories, fix filename spelling, add
extensions, or assume a file. For search, target is the literal filename
glob and destination is the folder. Unused fields must be empty strings.
Understand informal language, spelling errors and slang. If user asks a
question about how to do an action, negates it, requests multiple actions,
bulk changes, permission changes, undo/restore, or is unclear, use clarify.
Read-only bin/history requests are allowed, never empty or restore a bin.
Use locate for questions asking where a file is. Use create_file for a new empty file, never create_folder for a file. For creation in a named folder, use clarify unless the target is an explicit complete path. Do not ignore requested content.
Example: 'yo change demo name to study' -> {"intent":"rename","target":"demo","destination":"study"}
Example: 'lemme see what i deleted' -> {"intent":"recycle_bin","target":"","destination":""}
Example: 'don't delete demo.txt' -> {"intent":"clarify","target":"","destination":""}
"""


def decode_intent(raw, text):
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {"intent", "target", "destination"}
            or any(type(v) is not str or len(v) > 1024 for v in data.values())
            or data["intent"] not in INTENTS):
        raise PathDenied("Invalid model intent.")
    intent = data["intent"]
    if NEGATION.search(text):
        return {"intent": "clarify", "target": "", "destination": ""}
    required = FIELDS.get(intent, ())
    for field in ("target", "destination"):
        value = data[field]
        if field in required:
            # Model may extract spans, but may not invent a path or filename.
            if (not value.strip() or value != value.strip() or any(ord(c) < 32 for c in value)
                    or not re.search(r"(?<![\w./\\-])" + re.escape(value) + r"(?![\w./\\-])", text, re.I)
                    or BULK.fullmatch(value)):
                raise PathDenied("Please specify a literal file or folder name.")
        elif value:
            raise PathDenied("Unexpected model argument.")
    return data


def _suggest(reference, policy, workspace, write):
    """Suggest visible direct children only; never automatically select one."""
    base = policy.check(workspace)
    if not base.is_dir():
        return []
    matches = []
    for index, child in enumerate(base.iterdir()):
        if index >= 1000:
            break
        try:
            path = policy.check(child, write=write)
            if not path.is_file():
                continue
        except (PathDenied, OSError):
            continue
        score = max(SequenceMatcher(None, reference.casefold(), path.name.casefold()).ratio(),
                    SequenceMatcher(None, reference.casefold(), path.stem.casefold()).ratio())
        if score >= 0.65:
            matches.append((score, path.name))
    return [name for _, name in sorted(matches, key=lambda item: (-item[0], item[1]))[:5]]


def resolve_file(reference, policy, workspace, write):
    source = _resolve(reference, policy, write, workspace)
    if source.is_file():
        return source
    if not _ABSOLUTE.match(reference):
        options = _suggest(reference, policy, workspace, write)
        if options:
            raise PathDenied("Which file did you mean? Repeat the request with an exact filename: "
                             + ", ".join(repr(name) for name in options))
    raise PathDenied(f"File not found: {reference!r}. No action taken.")


def prepare_intent(data, policy, workspace, context=None):
    intent, target, dest = data["intent"], data["target"], data["destination"]
    if intent in {"rename", "move", "copy", "delete"}:
        if REFERENCE.fullmatch(target):
            if context is None:
                raise PathDenied("Specify the file you mean.")
            source = context.resolve(write=intent != "copy")
        else:
            source = resolve_file(target, policy, workspace, intent != "copy")
        if intent == "delete":
            return "delete_file", {"path": str(source)}
        if intent == "rename":
            # Never silently append an extension or rewrite a proposed name.
            if source.suffix and not Path(dest).suffix:
                raise PathDenied(f"Specify the exact new filename, including extension if intended (e.g. {dest + source.suffix!r}).")
            return "rename_file", {"source": str(source), "new_name": dest}
        folder = _resolve(dest, policy, True, workspace)
        return intent + "_file", {"source": str(source), "destination_folder": str(folder)}
    if intent in {"create_file", "create_folder"}:
        return intent, {"path": str(_resolve(target, policy, True, workspace))}
    if intent == "list":
        return "list_directory", {"directory": str(_resolve(target, policy, False, workspace))}
    if intent == "search":
        return "search_files", {"pattern": target, "directory": str(_resolve(dest, policy, False, workspace)), "recursive": True}
    raise PathDenied("Please clarify one file operation at a time.")


def run_semantic(text, classify, read_command, policy=None, workspace=None, execute=execute_tool_call, context=None):
    """One model inference, then Python resolution and shared executor."""
    try:
        if NEGATION.search(text):
            return "No action taken. Please clarify your request."
        data = decode_intent(classify(text), text)
        intent = data["intent"]
        if intent in READ_COMMANDS:
            read_command(READ_COMMANDS[intent])
            return "Read-only request completed."
        if intent == "clarify":
            return "Please specify one operation and the exact file or folder you mean."
        policy = AccessPolicy.load() if policy is None else policy
        workspace = DEFAULT_WORKSPACE if workspace is None else workspace
        if intent == "locate":
            target = data["target"]
            if REFERENCE.fullmatch(target):
                if context is None:
                    raise PathDenied("Specify a filename.")
                return context.location()
            if context is not None and context.path is not None and context.path.name.casefold() == target.casefold():
                return context.location()
            # Exact filename search, bounded to the approved default workspace.
            if _ABSOLUTE.match(target):
                return f"Current file: {resolve_file(target, policy, workspace, False)}"
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", target):
                raise PathDenied("Specify an exact filename.")
            base = policy.check(workspace)
            matches = []
            pending = [base]
            inspected = 0
            while pending:
                folder = pending.pop()
                for child in folder.iterdir():
                    inspected += 1
                    if inspected > 5000:
                        raise PathDenied("Search limit reached; specify a folder.")
                    try:
                        p = policy.check(child)
                        if p.is_dir():
                            pending.append(p)
                        elif p.is_file() and p.name.casefold() == target.casefold():
                            matches.append(str(p))
                    except (OSError, PathDenied):
                        continue
            return "\n".join(matches) if matches else "No accessible matching file."
        if intent == "create_folder" and re.search(r"\bfile\b", text, re.I) and not re.search(r"\b(?:folder|directory)\b", text, re.I):
            raise PathDenied("File and folder creation are different; please specify the file.")
        call = prepare_intent(data, policy, workspace, context)
        result = execute(*call)
        return str(result.get("error", result.get("result")))
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        return f"No action taken or request failed: {exc}"
