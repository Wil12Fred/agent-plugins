"""What a change in Codex's files means for its sessions, for whoever hears them change.

* ``sessions/YYYY/MM/DD/rollout-*-<id>.jsonl``: a transcript. A ``message`` (``response_item``) of
  the person or the agent, or what Codex says of them (``user_message``, ``agent_message``), is a
  ``message``; a turn that starts or ends (``task_started``, ``task_complete``, ``turn_aborted``)
  a ``status``. Only the bytes added since the last look are read.
* ``state_*.sqlite`` (and its ``-wal``): names and the archived ones. Codex writes it at every
  turn, so a change there is news only for the sessions whose name or archive state differs.

Codex keeps no file per running client: that one opens or closes is not heard here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from codex_sessions import config
from codex_sessions.state import thread_metadata
from codex_sessions.transcripts import UUID_RE

MOST_READ = 1_000_000
"""The most of a transcript read at one change."""
TURNS = ("task_started", "task_complete", "turn_aborted")
SAID = ("user_message", "agent_message")


def _meaning(line: bytes) -> str:
    if b'"type"' not in line:
        return ""
    try:
        record: Any = json.loads(line)
    except ValueError:
        return ""
    if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
        return ""
    payload = record["payload"]
    kind = record.get("type")
    if kind == "response_item" and payload.get("type") == "message":
        return "message" if payload.get("role") in ("user", "assistant") else ""
    if kind == "event_msg":
        if payload.get("type") in TURNS:
            return "status"
        if payload.get("type") in SAID:
            return "message"
    return ""


class Changes:
    """What was seen of Codex's files, and what a change to one of them means."""

    def __init__(self) -> None:
        root = config.current().sessions_dir
        self.read_to: dict[Path, int] = {}
        for path in root.rglob("*.jsonl") if root.is_dir() else []:
            try:
                self.read_to[path] = path.stat().st_size
            except OSError:
                continue
        self.known = self._known()

    @staticmethod
    def _known() -> dict[str, tuple[str, bool]]:
        return {
            sid: (str(one.get("name") or ""), bool(one.get("archived")))
            for sid, one in thread_metadata().items()
        }

    def watch_paths(self) -> list[tuple[Path, int]]:
        current = config.current()
        return [(current.sessions_dir, 3), (current.home, 0)]

    def changes(self, path: Path, kind: str) -> list[tuple[str, str]]:
        root = config.current().sessions_dir
        if path.suffix == ".jsonl" and root in path.parents:
            return self._transcript(path, kind)
        if path.parent == config.current().home and path.name.startswith("state_"):
            return self._state()
        return []

    def _transcript(self, path: Path, kind: str) -> list[tuple[str, str]]:
        found = UUID_RE.search(path.name)
        if not found:
            return []
        sid = found.group(1)
        if kind == "deleted":
            self.read_to.pop(path, None)
            return [(sid, "changed")]
        try:
            size = path.stat().st_size
        except OSError:
            return []
        start = self.read_to.get(path, 0 if kind == "created" else max(0, size - MOST_READ))
        if size < start:
            self.read_to[path] = size
            return [(sid, "changed")]
        start = max(start, size - MOST_READ)
        try:
            with path.open("rb") as handle:
                handle.seek(start)
                added = handle.read(size - start)
        except OSError:
            return []
        whole = added.rfind(b"\n") + 1
        self.read_to[path] = start + whole
        meant = {_meaning(line) for line in added[:whole].splitlines()}
        if "status" in meant:
            return [(sid, "status")]
        if "message" in meant:
            return [(sid, "message")]
        return [(sid, "changed")] if kind == "created" else []

    def _state(self) -> list[tuple[str, str]]:
        now = self._known()
        if not now and self.known:
            return []  # not readable this moment (written): what it says is read at the next
        was, self.known = self.known, now
        return [(sid, "changed") for sid in now.keys() | was.keys() if now.get(sid) != was.get(sid)]
