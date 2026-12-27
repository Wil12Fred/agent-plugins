"""What a session asks permission for, read; and the answer a person would give, typed.

While it asks, its state file says ``status: waiting`` and ``waitingFor: "permission prompt"``, and
the end of its transcript already holds the call it wants to make: the last ``tool_use`` that no
``tool_result`` follows. Measured with Claude Code 2.1.358, in tmux:

* the first option is always the one that allows it this once ("1. Yes"); the others change with
  the case ("Yes, and don't ask again for …", "No"), so only that one is given from here;
* the key ``1`` takes it at once, with no Enter after it;
* ESC refuses it: the call ends "Interrupted · What should Claude do instead?", the session is
  ``idle``, and the next message tells it what to do instead.

The transcript can be behind: on 2026-12-26 an ``Edit`` outside the session's folder was asked
while its call was not written yet. Then the question on the screen is what is asked
(:func:`on_screen`), named by its words.

``sandbox request`` and ``worker request`` are permissions too, but their prompt was not measured:
nothing is typed into them.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Sequence
from typing import Any

import terminals
from opscore.said import Said, said

from claude_sessions import live, transcripts

ASKING = "permission prompt"
"""The ``waitingFor`` whose prompt was measured."""
MOST_TEXT = 300
"""How much of what it would do is said: a line to tell what it is, not the whole input."""
ALLOW, DENY = "1", "\x1b"
PATIENCE, STEP = 6.0, 0.25
"""Seconds for the prompt to go once answered, and between looks."""
FIRST_ALLOWS = re.compile(r"^\W*1\.\s+(Yes|Allow)\b", re.IGNORECASE)
"""The first option of the prompt on the screen, when the screen can be read: it allows."""
QUESTION = re.compile(r"^\W*(Do you want to .{1,200}\?)\s*$")
"""The question above the options, as the prompt words it."""
SCREEN = "screen-"
"""How the id of a call read from the screen begins: it has no id of its own yet. Letters, digits,
``-`` and ``_`` only: sessions-api takes no other id back ("screen:…" was refused, 2026-12-26)."""
TOOLS = (("make this edit", "Edit"), ("create", "Write"), ("proceed", "Bash"))
"""Which tool a question is about, by its words; another is "Permission"."""
PATHS = {
    "Edit": "file_path",
    "Write": "file_path",
    "Read": "file_path",
    "NotebookEdit": "notebook_path",
}


def _summary(name: str, given: Any) -> str:
    """What the call would do, in a line."""
    given = given if isinstance(given, dict) else {}
    if name == "Bash":
        text = str(given.get("command") or "")
    elif name in PATHS:
        text = str(given.get(PATHS[name]) or "")
    elif name in ("WebFetch", "WebSearch"):
        text = str(given.get("url") or given.get("query") or "")
    else:
        text = json.dumps(given, ensure_ascii=False, sort_keys=True)
    text = " ".join(text.split())
    return text if len(text) <= MOST_TEXT else text[: MOST_TEXT - 1] + "…"


def _read(lines: Sequence[str]) -> tuple[dict[str, Any] | None, set[str]]:
    """The last call no result followed, and the ids of the calls that have a result."""
    last: dict[str, Any] | None = None
    ended: set[str] = set()
    for line in lines:
        if '"tool_use' not in line and '"tool_result"' not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("isSidechain"):
            continue
        if record.get("type") not in ("user", "assistant"):
            continue
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("id"):
                last = block
            elif block.get("type") == "tool_result":
                ended.add(str(block.get("tool_use_id")))
    return (last if last and str(last["id"]) not in ended else None), ended


def pending(lines: Sequence[str]) -> dict[str, str] | None:
    """``{id, tool, text}``: the call a session asks permission for, given the end of its
    transcript; ``None`` when every call it made has a result."""
    call, _ = _read(lines)
    if call is None:
        return None
    name = str(call.get("name") or "")
    return {"id": str(call["id"]), "tool": name, "text": _summary(name, call.get("input"))}


def on_screen(shown: str | None) -> dict[str, str] | None:
    """``{id, tool, text}`` of the question a screen shows, when its first option allows it as was
    measured; ``None`` otherwise. The id is made of the words, so the same question keeps it."""
    lines = [line.strip() for line in (shown or "").splitlines()]
    for at, line in enumerate(lines):
        if FIRST_ALLOWS.match(line):
            asked = next((m.group(1) for m in map(QUESTION.match, reversed(lines[:at])) if m), "")
            if not asked:
                return None
            low = asked.lower()
            tool = next((name for words, name in TOOLS if words in low), "Permission")
            key = hashlib.sha256(asked.encode()).hexdigest()[:12]
            return {"id": SCREEN + key, "tool": tool, "text": asked}
    return None


def _state(sid: str) -> dict[str, Any] | None:
    return next((d for d in live.session_files() if d.get("sessionId") == sid), None)


def asking(
    sid: str,
    state: dict[str, Any] | None = None,
    lines: Sequence[str] | None = None,
) -> dict[str, str] | None:
    """The call the session ``sid`` asks permission for now, when that prompt can be answered from
    here; ``None`` otherwise."""
    state = state if state is not None else _state(sid)
    if not state or state.get("status") != live.WAITING or state.get("waitingFor") != ASKING:
        return None
    path = transcripts.find_session(sid)
    found = pending(lines if lines is not None else transcripts.tail(path)) if path else None
    pid = state.get("pid")
    if found is None and isinstance(pid, int):
        return on_screen(terminals.screen(pid))
    return found


def _ended(sid: str, call_id: str) -> bool:
    """The prompt for ``call_id`` is gone: the call has a result, or the session asks nothing."""
    state = _state(sid)
    if not state or state.get("status") != live.WAITING:
        return True
    if call_id.startswith(SCREEN):
        now = asking(sid, state)
        return now is None or now["id"] != call_id
    path = transcripts.find_session(sid)
    _, ended = _read(transcripts.tail(path)) if path else (None, set())
    return call_id in ended


GONE = Said("That permission is not asked any more.", "claude.permission_gone")


def answer(sid: str, call_id: str, allow: bool) -> tuple[bool, str]:
    """Allow, this once, or refuse the call ``call_id`` the session ``sid`` asks permission for:
    ``(done, words)``. Looked at again right before the key: answered in the terminal meanwhile,
    what is typed next would land in something else."""
    now = asking(sid)
    if now is None or now["id"] != call_id:
        return False, GONE
    pid = live.live_pid(sid)
    if not pid:
        return False, GONE
    if allow:
        shown = terminals.screen(pid)
        if shown is not None and not any(FIRST_ALLOWS.match(line) for line in shown.splitlines()):
            return False, Said(
                "Its terminal does not show the question as it was measured: answer it there.",
                "claude.permission_unmeasured",
            )
        ok, why = terminals.press(pid, ALLOW)
    else:
        ok, why = live.interrupt_live(pid)
    if not ok:
        return False, said(
            "could not answer in its terminal: {info}", "claude.permission_not_typed", info=why
        )
    started = time.monotonic()
    while time.monotonic() - started < PATIENCE:
        if _ended(sid, call_id):
            if allow:
                return True, Said("Allowed, this once.", "claude.permission_allowed")
            return True, Said("Refused. Tell it what to do instead.", "claude.permission_denied")
        time.sleep(STEP)
    return False, Said(
        "The key went in, but the question is still there: look at its terminal.",
        "claude.permission_stuck",
    )
