"""What runs inside a session: its subagents, and the commands it left in the background.

Both are read from what Claude Code keeps: a subagent's transcript lies in a folder beside its
session's, with a ``.meta.json`` that says what it was asked for; a command's id and output file
are in the transcript, and so is the notice that it ended. Nothing is run, and nothing here can
be written to. Neither is a documented interface (measured on 2.1.349).
"""

from __future__ import annotations

import json
import mmap
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_sessions import live, transcripts
from claude_sessions.activity import DETAILS, newest_turn

MOST = 60
"""The most things one look gives, the newest first."""
OUTPUT_BYTES = 20_000
"""How much of a command's output is read, from its end."""
ID = re.compile(r"[A-Za-z0-9]{4,40}")
NOTICE = re.compile(r"<task-id>(\w+)</task-id>.*?<status>(\w+)</status>", re.DOTALL)
ENDS = {"completed": "done", "failed": "failed", "killed": "stopped", "stopped": "stopped"}
ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


def _seconds(at: object) -> float:
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _about(given: object) -> str:
    """What a call says of itself, its description first."""
    if not isinstance(given, dict):
        return ""
    found = (given[k] for k in DETAILS if isinstance(given.get(k), str) and given[k].strip())
    return " ".join(str(next(found, "")).split())


STAMP = re.compile(rb'"timestamp":\s*"([^"]+)"')


def _from(whole: mmap.mmap, since: float) -> int:
    """Where the lines written since ``since`` begin, about: a transcript is written in order, so
    it is halved until there. A minute early, for a clock that is a little off."""
    low, high = 0, len(whole)
    while high - low > 1 << 16:
        middle = (low + high) // 2
        line = whole.find(b"\n", middle) + 1
        stamp = STAMP.search(whole, line, min(len(whole), line + (1 << 16))) if line else None
        if stamp is None or _seconds(stamp.group(1).decode()) >= since - 60:
            high = middle
        else:
            low = middle
    return whole.rfind(b"\n", 0, low) + 1


def _marked(handle: Any, marks: tuple[bytes, ...], since: float = 0.0) -> list[bytes]:
    """The lines that hold one of ``marks``, in order, of those written since ``since``: looked
    for in the bytes, which is many times quicker than going line by line."""
    try:
        whole = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
    except ValueError:  # empty
        return []
    starts: set[int] = set()
    with whole:
        first = _from(whole, since) if since else 0
        for mark in marks:
            at = whole.find(mark, first)
            while at >= 0:
                start = whole.rfind(b"\n", 0, at) + 1
                starts.add(start)
                end = whole.find(b"\n", at)
                at = whole.find(mark, end if end >= 0 else len(whole))
        lines = []
        for start in sorted(starts):
            end = whole.find(b"\n", start)
            lines.append(whole[start : end if end >= 0 else len(whole)])
    return lines


def _commands(
    path: Path, named: bool = True, since: float = 0.0
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """``(commands by id, how each thing that ended did)``. The whole transcript is gone through,
    but only the few lines that can say either are parsed; ``named``: the calls too, which say
    what each command is, and are most of a transcript's lines. Not named, only what was written
    since ``since`` is read."""
    calls: dict[str, dict[str, Any]] = {}
    found: dict[str, dict[str, Any]] = {}
    ends: dict[str, str] = {}
    try:
        handle = path.open("rb")
    except OSError:
        return found, ends
    with handle:
        marks = (b'"backgroundTaskId"', b"<task-notification>", b'"task_id"')
        lines = handle if named else _marked(handle, marks, since)
        for raw in lines:
            started = b'"backgroundTaskId"' in raw
            ended = b"<task-notification>" in raw
            task_result = b'"toolUseResult"' in raw and b'"task_id"' in raw
            if not (started or ended or task_result or (named and b'"tool_use"' in raw)):
                continue
            try:
                record = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            message = record.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            blocks = (
                [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            )
            if record.get("type") == "assistant":
                for block in blocks:
                    if block.get("type") == "tool_use" and block.get("name") == "Bash":
                        calls[str(block.get("id"))] = block.get("input") or {}
            result = record.get("toolUseResult")
            if started and isinstance(result, dict) and result.get("backgroundTaskId"):
                key = str(result["backgroundTaskId"])
                call = next(
                    (calls.get(str(b.get("tool_use_id"))) for b in blocks if "tool_use_id" in b),
                    None,
                )
                found[key] = {
                    "call": call or {},
                    "at": _seconds(record.get("timestamp")),
                    "output": str(result.get("backgroundOutputPath") or ""),
                }
            # TaskStop has no queue-operation notice. Its structured result is the authoritative
            # end: do not infer this from a quoted message in the transcript.
            stopped = result if isinstance(result, dict) else None
            if (
                isinstance(stopped, dict)
                and isinstance(stopped.get("task_id"), str)
                and str(stopped.get("message") or "").startswith("Successfully stopped task:")
            ):
                ends[stopped["task_id"]] = "stopped"
            # Where a notice is kept: not in what a person or a tool said, which may quote one.
            if ended and record.get("type") == "queue-operation":
                for key, status in NOTICE.findall(str(record.get("content") or "")):
                    ends[key] = ENDS.get(status, "done")
    return found, ends


def _agents(path: Path) -> list[tuple[str, Path, dict[str, Any]]]:
    """``(id, transcript, what its meta file says)`` of each subagent."""
    found = []
    for one in (path.parent / path.stem / "subagents").glob("agent-*.jsonl"):
        try:
            meta = json.loads(one.with_suffix(".meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        found.append((one.stem.removeprefix("agent-"), one, meta if isinstance(meta, dict) else {}))
    return found


def _since(sid: str) -> float | None:
    """When the session's process began, in epoch seconds; ``None``: it does not run."""
    file = next((d for d in live.session_files() if d.get("sessionId") == sid), None)
    if file is None:
        return None
    began = file.get("startedAt")
    return began / 1000 if isinstance(began, int | float) else 0.0


def inside(sid: str, named: bool = True) -> list[dict[str, Any]]:
    """``{id, kind, name, about, state, at}`` of each, the newest first. ``kind``: ``agent`` or
    ``command``; ``state``: ``running``, ``done``, ``failed`` or ``stopped``; ``at``: epoch
    seconds. What had not ended when its session's process did was stopped with it."""
    path = transcripts.find_session(sid)
    if path is None:
        return []
    since = _since(path.stem)
    # Unnamed, what was left before this process began is not read: it was stopped with it.
    commands, ends = _commands(path, named, 0.0 if named or since is None else since)

    def state(key: str, at: float, finished: bool = False) -> str:
        if key in ends:
            return ends[key]
        if finished:
            return "done"
        return "running" if since is not None and at >= since else "stopped"

    rows = []
    for key, file, meta in _agents(path):
        try:
            at = file.stat().st_mtime
        except OSError:
            continue
        rows.append(
            {
                "id": key,
                "kind": "agent",
                "name": str(meta.get("description") or meta.get("agentType") or "Subagent"),
                "about": str(meta.get("agentType") or ""),
                "state": state(key, at, bool(meta.get("finished"))),
                "at": at,
            }
        )
    for key, one in commands.items():
        command = " ".join(str(one["call"].get("command") or "").split())
        rows.append(
            {
                "id": key,
                "kind": "command",
                "name": (_about(one["call"]) or "Command")[:200],
                "about": command[:200],
                "state": state(key, one["at"]),
                "at": one["at"],
            }
        )
    # What runs is looked for first, and a long session has hundreds that ended.
    rows.sort(key=lambda r: (r["state"] == "running", r["at"]), reverse=True)
    return rows[:MOST]


def _end_of(path: Path) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            start = max(0, handle.tell() - OUTPUT_BYTES)
            handle.seek(start)
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    text = ESCAPES.sub("", text[text.find("\n") + 1 :] if start else text)
    # A progress line is written over itself: only its last state was on the screen.
    return "\n".join(line.rstrip("\r").rsplit("\r", 1)[-1] for line in text.split("\n"))


def look(sid: str, key: str) -> dict[str, Any] | None:
    """One of them as it is now: a subagent's ``steps``, a command's ``output`` (its end).
    ``None``: this session has no such thing."""
    path = transcripts.find_session(sid)
    if path is None or not ID.fullmatch(key):
        return None
    row = next((r for r in inside(sid) if r["id"] == key), None)
    if row is None:
        return None
    if row["kind"] == "agent":
        file = path.parent / path.stem / "subagents" / f"agent-{key}.jsonl"
        _, steps = newest_turn(file, of_agent=True)
        if row["state"] != "running":
            steps = [{**s, "state": "stopped"} if s["state"] == "running" else s for s in steps]
        return {**row, "steps": steps}
    # The path is the transcript's word: only a file where Claude Code keeps this one is opened.
    output = Path(_commands(path)[0][key]["output"])
    own = output.name == f"{key}.output" and output.parent.name == "tasks"
    return {**row, "output": _end_of(output) if own and not output.is_symlink() else ""}


def running(sid: str) -> dict[str, int] | None:
    """``{agents, commands}``: how many of each go on in it; ``None`` when none does. What the
    list says of a session whose turn may be over while they still run."""
    # Counted, not named: a long session's calls took a second to read for ten of them.
    rows = [row["kind"] for row in inside(sid, named=False) if row["state"] == "running"]
    agents, commands = rows.count("agent"), rows.count("command")
    return {"agents": agents, "commands": commands} if agents or commands else None
