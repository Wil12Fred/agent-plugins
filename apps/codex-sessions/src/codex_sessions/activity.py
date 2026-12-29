"""What a session is doing: the commands it runs and what it says, in its newest turn.

Read from the end of the transcript, which Codex writes to as each step starts and ends, so
it can be asked every second. Nothing is run."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from codex_sessions import config, permissions, state, transcripts

MOST_STEPS = 30
MOST_INSIDE = 60
MOST_TEXT = 1000
MOST_DETAIL = 200
COMMAND = re.compile(r"""\bcmd"?\s*:\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)""")
"""The command inside an ``exec`` call, whose input is a script."""
TOOL = re.compile(r"\btools\.(\w+)")
CALLS = ("custom_tool_call", "function_call")
OUTPUTS = ("custom_tool_call_output", "function_call_output")


def _clip(text: str, most: int) -> str:
    return text if len(text) <= most else text[: most - 1] + "…"


def _unquoted(literal: str) -> str:
    """The text of a quoted command; one JSON cannot read is shown as it is written."""
    if literal.startswith('"'):
        try:
            return str(json.loads(literal))
        except json.JSONDecodeError:
            pass
    return literal[1:-1]


def _call(payload: dict[str, Any]) -> tuple[str, str]:
    """``(tool, what it is about)``: a command, or only the tool's name, since the rest of an
    input can hold a whole file."""
    name = str(payload.get("name") or "")
    given = payload.get("input") or payload.get("arguments")
    text = given if isinstance(given, str) else ""
    found = [_unquoted(m) for m in COMMAND.findall(text)]
    inner = list(dict.fromkeys(TOOL.findall(text))) if name == "exec" else []
    detail = " ; ".join(" ".join(one.split()) for one in found)
    return ", ".join(inner) or name, _clip(detail, MOST_DETAIL)


def newest_turn(path: Path) -> tuple[bool, str, list[dict[str, str]]]:
    """``(not ended, when it began, its steps)``."""
    unfinished, since = False, ""
    steps: list[dict[str, str]] = []
    calls: dict[str, dict[str, str]] = {}
    for line in transcripts._tail(path):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload") if isinstance(record, dict) else None
        if not isinstance(payload, dict):
            continue
        kind, at = payload.get("type"), str(record.get("timestamp") or "")
        if kind == "task_started":
            unfinished, since, steps, calls = True, at, [], {}
        elif kind in ("task_complete", "turn_aborted"):
            unfinished = False
        elif kind in CALLS:
            name, detail = _call(payload)
            call = {"kind": "tool", "name": name, "text": detail, "state": "running", "at": at}
            calls[str(payload.get("call_id"))] = call
            steps.append(call)
        elif kind in OUTPUTS:
            if done := calls.get(str(payload.get("call_id"))):
                done["state"] = "done"
        elif kind == "agent_message" or (kind == "message" and payload.get("role") == "assistant"):
            said = payload.get("message") or transcripts._content_text(payload.get("content"))
            text = _clip(str(said).strip(), MOST_TEXT)
            # Codex writes the same words in both shapes.
            if text and not any(s["kind"] == "text" and s["text"] == text for s in steps[-2:]):
                steps.append({"kind": "text", "text": text, "state": "done", "at": at})
    return unfinished, since, steps[-MOST_STEPS:]


def held(path: Path) -> dict[str, Any]:
    """``{tokens, window}`` after the last answer; ``{}`` before any says them."""
    for line in reversed(transcripts._tail(path)):
        if '"token_count"' not in line:
            continue
        try:
            payload = json.loads(line).get("payload") or {}
        except (ValueError, AttributeError):
            continue
        info = payload.get("info") if payload.get("type") == "token_count" else None
        tokens = (info.get("last_token_usage") or {}).get("total_tokens") if info else None
        if info and tokens:
            return {"tokens": tokens, "window": info.get("model_context_window")}
    return {}


def activity(sid: str) -> dict[str, Any]:
    """``{running, since, steps}`` of the newest turn, and what the model holds (``held``)."""
    path = transcripts.transcript_of(sid)
    if path is None:
        return {"running": False, "since": "", "steps": []}
    running, since, steps = newest_turn(path)
    if running:
        # A turn whose process died never ends in the transcript: it must also be fresh, or
        # Codex's own log must say it goes on.
        fresh = time.time() - path.stat().st_mtime <= config.current().active_window
        running = fresh or state.active_turns().get(sid, False)
    if not running:
        steps = [{**s, "state": "stopped"} if s["state"] == "running" else s for s in steps]
    known = held(path)
    now = {
        "running": running,
        "since": since,
        "steps": steps,
        **({"held": known} if known else {}),
    }
    if asked := permissions.asking(sid):
        now["needs"] = asked
    return now


def inside(sid: str) -> list[dict[str, Any]]:
    """The subagents of a session, the newest first: ``{id, kind: "agent", name, about, state,
    at}``. Each is a thread of its own that names its parent. Codex writes down no command left
    in the background, so none is given."""
    return [
        {
            "id": s.sid,
            "kind": "agent",
            "name": transcripts.shorten(s.first_user or "Subagent", 200),
            "about": s.model or "",
            "state": "running" if activity(s.sid)["running"] else "done",
            "at": s.mtime,
        }
        for s in transcripts.load_sessions()
        if s.parent == sid
    ][:MOST_INSIDE]


def look(sid: str, key: str) -> dict[str, Any] | None:
    """One of them as it is now, with its ``steps``. ``None``: this session has no such thing."""
    row = next((r for r in inside(sid) if r["id"] == key), None)
    return {**row, "steps": activity(key)["steps"]} if row else None
