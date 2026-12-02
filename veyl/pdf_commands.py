"""Recognize explicit PDF commands without involving the model."""
import re
from pathlib import Path
from .language import _TOKEN, _ABSOLUTE, _unquote
from .path_policy import AccessPolicy, DEFAULT_WORKSPACE, PathDenied

_PREFIX = r"(?:(?:yo|hey|bro|please)[, ]+)*"
_SRC = r"(?P<source>" + _TOKEN + r")"
_SAVE = r"(?: save as (?P<destination>" + _TOKEN + r"))?"
_NUM = r"[0-9]{1,7}"
_PATTERNS = [
    (re.compile(_PREFIX + r"how many pages (?:are in|in|does) " + _SRC + r"(?: have)?", re.I), "pdf_page_count"),
    (re.compile(_PREFIX + r"rotate page (?P<page>" + _NUM + r") (?:of|in) " + _SRC + r" by (?P<angle>" + _NUM + r") degrees?" + _SAVE, re.I), "pdf_rotate"),
    (re.compile(_PREFIX + r"(?:remove|delete) page (?P<page>" + _NUM + r") from " + _SRC + _SAVE, re.I), "pdf_remove"),
    (re.compile(_PREFIX + r"extract pages (?P<start>" + _NUM + r") (?:to|through) (?P<end>" + _NUM + r") from " + _SRC + _SAVE, re.I), "pdf_extract"),
]


def _path(token, policy, workspace, write=False):
    value = _unquote(token)
    if _ABSOLUTE.match(value):
        return policy.check(value, write=write)
    if (not value or value in {".", ".."} or value.endswith((" ", "."))
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in value)):
        raise PathDenied("Use a workspace filename or quoted absolute path.")
    return policy.check(Path(workspace) / value, write=write)


def run_pdf_command(text, execute, context=None, policy=None, workspace=None):
    text = text.strip()
    for regex, name in _PATTERNS:
        candidate = text.removesuffix("?").rstrip() if name == "pdf_page_count" else text
        match = regex.fullmatch(candidate)
        if not match:
            continue
        try:
            policy = AccessPolicy.load() if policy is None else policy
            workspace = DEFAULT_WORKSPACE if workspace is None else workspace
            parts = match.groupdict()
            token = parts["source"]
            if token.lower() == "it":
                if context is None:
                    raise PathDenied("Specify a PDF filename.")
                source = context.resolve()
            else:
                source = _path(token, policy, workspace)
            if source.suffix.lower() != ".pdf":
                raise PathDenied("Specify a PDF file.")
            args = {"source": str(source)}
            if name != "pdf_page_count":
                suffix = {"pdf_rotate": "rotated", "pdf_remove": "removed",
                          "pdf_extract": "extracted"}[name]
                dest = (_path(parts["destination"], policy, workspace, write=True)
                        if parts.get("destination") else
                        policy.check(source.with_name(f"{source.stem}_{suffix}.pdf"), write=True))
                args["destination"] = str(dest)
                for key in ("page", "angle", "start", "end"):
                    if key in parts:
                        args[key] = int(parts[key])
            result = execute(name, args)
            if "error" in result:
                return str(result["error"])
            if name == "pdf_page_count":
                return f"{result['result']} page(s)."
            return f"Saved: {result['result']} (original preserved)."
        except (OSError, ValueError, RuntimeError, TypeError) as exc:
            return f"PDF request refused: {exc}"
    # Refuse unsupported page edits instead of letting the filesystem model
    # misinterpret them as deletion of an entire file.
    if (re.search(r"\b(?:rotate|remove|delete|extract|rearrange|split|merge|compress|edit|insert|add)\b", text, re.I)
            and re.search(r"\bpages?\b(?!\.)", text, re.I)
            or re.search(r"\b(?:rotate|extract|rearrange|split|merge|compress|edit)\b", text, re.I)
            and re.search(r"\.pdf\b|\bpdfs?\b", text, re.I)):
        return "Unsupported PDF request. Use explicit page count, rotate, remove or extract commands."
    return None
