"""What a session is doing: the tools it runs and what it says, in its newest turn.

Read from the end of the transcript, which Claude Code writes to as each step is done or
starts, so it can be asked every second. Nothing is run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_sessions import forms, live, modes, noted, permissions, transcripts

MOST_STEPS = 30
MOST_TEXT = 1000
AGENT_TEXT = 20_000
HANDBACK = "SubagentHandback"
"""The tool a subagent gives its report with: its words, and not something it did."""
MOST_DETAIL = 200
DETAILS = ("description", "command", "file_path", "pattern", "query", "url", "skill", "prompt")
"""The inputs that say what a tool call is about, the clearest first. No other is shown: an
input can hold a whole file."""


def _clip(text: str, most: int) -> str:
    return text if len(text) <= most else text[: most - 1] + "…"


def _detail(given: object) -> str:
    if not isinstance(given, dict):
        return ""
    for key in DETAILS:
        value = given.get(key)
        if isinstance(value, str) and value.strip():
            return _clip(" ".join(value.split()), MOST_DETAIL)
    return ""


def newest_turn(
    path: Path, *, of_agent: bool = False, lines: list[str] | None = None
) -> tuple[str, list[dict[str, str]]]:
    """``(when it began, its steps)``: every step since the last thing it was told. ``of_agent``:
    the transcript is a subagent's, whose words are its report and are hardly cut."""
    most = AGENT_TEXT if of_agent else MOST_TEXT
    since = ""
    steps: list[dict[str, str]] = []
    calls: dict[str, dict[str, str]] = {}
    for line in lines if lines is not None else transcripts.tail(path):
        if '"user"' not in line and '"assistant"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = record.get("type") if isinstance(record, dict) else None
        message = record.get("message") if kind in ("user", "assistant") else None
        if not isinstance(message, dict) or record.get("isMeta"):
            continue
        if record.get("isSidechain") and not of_agent:
            continue
        content, at = message.get("content"), str(record.get("timestamp") or "")
        blocks: list[Any] = content if isinstance(content, list) else []
        blocks = [b for b in blocks if isinstance(b, dict)]
        if kind == "user":
            results = [b for b in blocks if b.get("type") == "tool_result"]
            for result in results:
                if call := calls.get(str(result.get("tool_use_id"))):
                    call["state"] = "failed" if result.get("is_error") else "done"
            if not results:
                since, steps, calls = at, [], {}
            continue
        for block in blocks:
            if words := transcripts.words(record, block):
                said = _clip(words, most)
                steps.append({"kind": "text", "text": said, "state": "done", "at": at})
            elif block.get("name") == HANDBACK and isinstance(block.get("input"), dict):
                said = _clip(str(block["input"].get("message") or "").strip(), most)
                steps.append({"kind": "text", "text": said, "state": "done", "at": at})
            elif block.get("type") == "tool_use":
                call = {
                    "kind": "tool",
                    "name": str(block.get("name") or ""),
                    "text": _detail(block.get("input")),
                    "state": "running",
                    "at": at,
                }
                calls[str(block.get("id"))] = call
                steps.append(call)
    return since, steps[-MOST_STEPS:]


def activity(sid: str, lines: list[str] | None = None) -> dict[str, Any]:
    """``{running, since, steps}`` of the newest turn; what the model holds (``held``); and what
    the session needs of a person (``needs``, as in a listing, and with the ``form`` it shows when
    that is what is open and can be answered: :mod:`claude_sessions.forms`). An open one has its
    permission ``mode`` too, when it can be told (:func:`claude_sessions.modes.mode`)."""
    path = transcripts.find_session(sid)
    lines = lines if lines is not None else (transcripts.tail(path) if path else [])
    since, steps = newest_turn(path, lines=lines) if path else ("", [])
    running = any(
        d.get("sessionId") == sid and d.get("status") == "busy" for d in live.session_files()
    ) and not (path and transcripts.turn_over(lines))
    if not running:  # it was stopped: nothing is running any more
        steps = [{**s, "state": "stopped"} if s["state"] == "running" else s for s in steps]
    now: dict[str, Any] = {"running": running, "since": since, "steps": steps}
    file = next((d for d in live.session_files() if d.get("sessionId") == sid), None)
    now["needs"] = live.needs(file) if file else None
    needs = now["needs"]
    if path and needs and needs["open"] and needs["kind"] == "answer":
        form = forms.pending(sid, lines)
        now["needs"] = {**needs, "form": form} if form else needs
    if (
        needs
        and needs["open"]
        and "form" not in now["needs"]
        and needs["kind"] in ("answer", "dialog")
    ):
        menu = forms.on_screen(sid, file)  # a menu Claude Code draws itself, read off its screen
        now["needs"] = {**needs, "form": menu} if menu else needs
    if file and needs and needs["open"] and needs["kind"] == "permission":
        asked = permissions.asking(sid, file, lines)
        now["needs"] = {**needs, "permission": asked} if asked else needs
    pid = file.get("pid") if file else None
    if pid and (mode := modes.mode(pid, lines)):
        now["mode"] = mode
    if path and (held := noted.held(path, lines)).model:
        now["held"] = {
            "model": held.model,
            "effort": held.effort,
            "tokens": held.tokens,
            "window": held.window,
        }
    return now
