"""What reaches a session and no person wrote: another session's message, a notice about one.

Claude Code keeps both among the user's messages, marked meta, with who sent it in ``origin``.
Around the words it writes others, for the model: whose they are, and what they may not do. A
wrapper that is not known is left as it is: showing too much loses nothing.
"""

from __future__ import annotations

import html
import re
from typing import Any

_WRAPPED = re.compile(
    r"<cross-session-message\b(?P<about>[^>]*)>\n?(?P<body>.*?)\n?</cross-session-message>", re.S
)
_NAME = re.compile(r'\bfrom-name="([^"]*)"')
_ARTIFACTS = re.compile(
    r"\s*<artifact-content-authored-by-others/>\nThe session that sent this message has handled "
    r"Artifact content [^\n]*(?=\n|\Z)"
)
_NOTICE = "[Cross-session idle notice]"
_IDLE = re.compile(r'"(?P<name>.*?)", which you asked to be notified about, is idle now\b')


def heard(text: str, origin: Any) -> dict[str, str] | None:
    """``{role, from, content}`` of a meta message; ``None``: nothing a person would read.

    ``agent``: another session's words. ``notice``: something that happened to one. A report of the
    session's own subagent is neither: it is the session's work, told where its subagents are."""
    origin = origin if isinstance(origin, dict) else {}
    if text.startswith(_NOTICE):
        idle = _IDLE.search(text)
        name = idle["name"] if idle else ""
        words = f"{name} is idle" if idle else text.removeprefix(_NOTICE).strip()
        return {"role": "notice", "from": name, "content": words}
    wrapped = _WRAPPED.search(text)
    if origin.get("senderTaskId") or not (origin.get("kind") == "peer" or wrapped):
        return None
    name, body = str(origin.get("name") or ""), str(origin.get("body") or "")
    if wrapped:
        known = _NAME.search(wrapped["about"])
        name = name or (html.unescape(known[1]) if known else "")
        body = body or wrapped["body"]
    said = _ARTIFACTS.sub("", body or text).strip()
    return {"role": "agent", "from": name, "content": said} if said else None
