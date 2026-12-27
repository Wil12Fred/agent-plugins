"""The permission mode of an open session: told, and changed as a person would.

Shift+Tab goes through the modes and the footer says at once which is on; the transcript says it
only with the next prompt. So it is changed only where the screen can be read, one key at a time,
reading it after each. Measured with Claude Code 2.1.351:

* manual -> accept edits -> plan -> auto -> manual;
* a session started in "don't ask" leaves it at the first key and never comes back to it;
* one started in "bypass permissions" has it in the cycle, after plan: it is gone through. That
  is why nothing is changed while a turn runs, which a mode passed on the way would let act.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any

import terminals
from opscore.said import Said, said

from claude_sessions import live, transcripts
from claude_sessions.tmuxworker import footer_mode, normalise, screen

OFFERED = ("manual", "acceptEdits", "plan", "auto")
"""What a session can be put in from here. Never the two that ask nobody."""
UNREAD = Said(
    "Its terminal cannot be read, so the mode could not be checked: change it there.",
    "claude.mode_unread",
)
WORKING = "esc to interrupt"
"""What the footer adds while a turn runs."""
SHIFT_TAB = "\x1b[Z"
MOST_KEYS = 8
PATIENCE, STEP = 3.0, 0.1
"""Seconds for the footer to change after a key, and between looks."""


def _shown(pid: int) -> str | None:
    pane = terminals.screen(pid)
    return footer_mode(pane) if pane else None


def _at_rest(sid: str, pid: int) -> bool:
    """Both its state file and its footer say that no turn runs. Asked of them and not of `claude
    agents`, which says nothing when it fails: a change went through while a turn ran (2026-12-17).
    ``shell`` is a turn that is over and left a command in the background."""
    file = next((d for d in live.session_files() if d.get("sessionId") == sid), None)
    if file is None or file.get("status") not in ("idle", "shell"):
        return False
    shown = screen(terminals.screen(pid) or "")
    return shown is not None and not any(WORKING in line for line in shown.footer)


def _noted(lines: Sequence[str]) -> str | None:
    """The mode of the last prompt, as the end of a transcript says."""
    for line in reversed(lines):
        if '"permissionMode"' not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        mode = record.get("permissionMode") if isinstance(record, dict) else None
        if isinstance(mode, str) and mode:
            return normalise(mode)
    return None


def mode(pid: int, lines: Sequence[str] | None = None) -> dict[str, Any] | None:
    """``{now, offered}`` for a running session; ``None`` when it cannot be told. With a terminal
    that cannot be read, ``now`` is the mode of its last prompt, nothing is ``offered`` and
    ``why`` says so."""
    if now := _shown(pid):
        return {"now": now, "offered": list(OFFERED)}
    if lines is None:
        state = next((d for d in live.session_files() if d.get("pid") == pid), None)
        path = transcripts.find_session(str(state.get("sessionId") or "")) if state else None
        lines = transcripts.tail(path) if path else []
    noted = _noted(lines)
    return {"now": noted, "offered": [], "why": UNREAD} if noted else None


def change(sid: str, wanted: str) -> tuple[bool, str, str]:
    """Put the open session ``sid`` in the mode ``wanted``: ``(changed, the mode it is in, words)``.
    The mode is read back, ``""`` when it cannot be."""
    if wanted not in OFFERED:
        return False, "", Said("That mode is not set from here.", "claude.mode_bad")
    file = next((d for d in live.session_files() if d.get("sessionId") == sid), None)
    if file is None:
        return False, "", said("`{short}` is not open", "claude.switch_closed", short=sid[:8])
    if live.prompt_open(sid):
        return False, "", live.prompt_is_open()
    pid = int(file["pid"])
    now = _shown(pid)
    if now is None:
        return False, "", UNREAD
    if now == wanted:
        return True, now, _in(now)
    if not _at_rest(sid, pid):
        return (
            False,
            now,
            Said("It is at work: wait for it to finish to change its mode.", "claude.mode_busy"),
        )
    first = now
    for _ in range(MOST_KEYS):
        if not _at_rest(sid, pid):
            break
        ok, _why = terminals.press(pid, SHIFT_TAB)
        seen = _after(pid, now) if ok else None
        if seen is None:
            break
        now = seen
        if now == wanted:
            return True, now, _in(now)
        if now == first:
            break  # all the way round: this session does not have it
    now = _shown(pid) or ""
    return (
        False,
        now,
        said(
            "The mode was not changed as asked; it is now {mode}.",
            "claude.mode_not",
            mode=now or "?",
        ),
    )


def _in(mode: str) -> Said:
    return said("Permission mode: {mode}.", "claude.mode_is", mode=mode)


def _after(pid: int, before: str) -> str | None:
    """The mode that the key led to; ``None`` when the footer did not change."""
    until = time.monotonic() + PATIENCE
    while time.monotonic() < until:
        time.sleep(STEP)
        if (now := _shown(pid)) and now != before:
            return now
    return None
