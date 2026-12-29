"""Read and answer the permission menu Codex draws in an interactive terminal."""

from __future__ import annotations

import hashlib
import re
from typing import Any

import terminals
from opscore.errors import NotFoundError
from opscore.said import Said, said

from codex_sessions import processes, transcripts

ALLOW = "1"
DENY = "\x1b"
SCREEN = "screen-"
OPTION = re.compile(r"^\s*›\s*1\.\s+(Yes|Allow)\b", re.IGNORECASE)
FOOTER = ("Press enter to confirm or esc to cancel", "enter to submit | esc to cancel")


def _asked(lines: list[str]) -> tuple[str, str, bool] | None:
    """Return ``(tool, complete text)`` for one of Codex's measured permission dialogs."""
    nonempty = [i for i, value in enumerate(lines) if value.strip()]
    footers = [i for i, value in enumerate(lines) if any(mark in value for mark in FOOTER)]
    if not footers or footers[-1] != nonempty[-1]:
        return None
    footer = footers[-1]
    options = [i for i in range(footer) if OPTION.match(lines[i])]
    if not options:
        return None
    at = options[-1]
    before = lines[:at]
    commands = [i for i, value in enumerate(before) if "Would you like to run" in value]
    tools = [i for i, value in enumerate(before) if "Allow " in value and " tool " in value]
    command = commands[-1] if commands else None
    tool_at = tools[-1] if tools else None
    if command is not None and (tool_at is None or command > tool_at):
        dollar = next(
            (
                i
                for i in range(command + 1, len(before))
                if before[i].lstrip().startswith("$ ")
            ),
            None,
        )
        if dollar is None:
            return (
                "command",
                "The command is not complete on screen; read it in its terminal.",
                False,
            )
        reason_at = next(
            (i for i in range(command + 1, dollar) if before[i].lstrip().startswith("Reason:")),
            None,
        )
        reason = (
            "\n".join(x.strip() for x in before[reason_at:dollar])
            if reason_at is not None
            else ""
        )
        cmd = "\n".join(
            x.lstrip()[2:] if x.lstrip().startswith("$ ") else x.strip()
            for x in before[dollar:]
        )
        return "command", (cmd + (f"\n{reason}" if reason else "")).strip(), True
    if tool_at is not None:
        text = "\n".join(x.strip() for x in before[tool_at:]).strip()
        match = re.search(r'tool\s+"([^"]+)"', before[tool_at])
        return (match.group(1) if match else "mcp", text, True)
    return "command", "The command is not complete on screen; read it in its terminal.", False


def _screen(shown: str | None) -> dict[str, Any] | None:
    """Parse a measured dialog, retaining completeness for the answer guard."""
    found = _asked((shown or "").splitlines())
    if not found:
        return None
    tool, text, complete = found
    key = hashlib.sha256(text.encode()).hexdigest()[:12]
    return {"id": SCREEN + key, "tool": tool, "text": text, "complete": complete}


def on_screen(shown: str | None) -> dict[str, str] | None:
    """Parse a measured dialog as the public ``{id, tool, text}`` permission shape."""
    found = _screen(shown)
    if not found:
        return None
    return {key: str(found[key]) for key in ("id", "tool", "text")}


def asking(sid: str) -> dict[str, Any] | None:
    try:
        session = transcripts.find_session(sid)
    except NotFoundError:
        return None
    if session is None:
        return None
    pid = processes.live_pid(session)
    if not pid:
        return None
    call = on_screen(terminals.screen(pid))
    if not call:
        return None
    return {
        "kind": "permission",
        "text": call["text"],
        "since": session.mtime,
        "open": True,
        "permission": call,
    }


GONE = Said("That permission is not asked any more.", "codex.permission_gone")


def answer(sid: str, call_id: str, allow: bool) -> tuple[bool, str]:
    """Answer option one once, only if the same dialog is still on the terminal."""
    try:
        session = transcripts.find_session(sid)
    except NotFoundError:
        session = None
    pid = processes.live_pid(session) if session else None
    shown = terminals.screen(pid) if pid else None
    now = _screen(shown)
    if not pid or not now or now["id"] != call_id or not now.get("complete", False):
        return False, GONE
    ok, why = terminals.press(pid, ALLOW if allow else DENY)
    if not ok:
        return False, said(
            "could not answer in its terminal: {info}", "codex.permission_not_typed", info=why
        )
    if allow:
        return True, said("Allowed, this once.", "codex.permission_allowed")
    return True, said("Refused.", "codex.permission_denied")
