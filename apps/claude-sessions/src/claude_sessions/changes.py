"""What a change in Claude Code's files means for its sessions, for whoever hears them change.

* ``projects/<folder>/<sid>.jsonl``: a transcript. Only a ``user`` or ``assistant`` record that was
  appended is a ``message``: Claude Code writes records of its own into it (``atis-latch``,
  ``data-flow-records``...), hours after the last message, and those are no news. Only the bytes
  added since the last look are read, from where the last whole line ended.
* ``sessions/<pid>.json``: one per running session, often written by renaming a new one over it.
  Its first sight is ``opened``, its removal ``closed``, another ``status`` a ``status``.

What was seen is kept in memory, by whoever asks, and starts from what is there now: the files that
were there before are not news.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from claude_sessions import live, paths

MOST_READ = 1_000_000
"""The most of a transcript read at one change: a file seen for the first time, or a jump."""
SAID = ("user", "assistant")


def _said(line: bytes) -> bool:
    if b'"type"' not in line or not (b'"user"' in line or b'"assistant"' in line):
        return False
    try:
        record = json.loads(line)
    except ValueError:
        return False
    return (
        isinstance(record, dict)
        and record.get("type") in SAID
        and not record.get("isSidechain")
        and not record.get("isMeta")
    )


class Changes:
    """What was seen of Claude Code's files, and what a change to one of them means."""

    def __init__(self) -> None:
        self.read_to: dict[Path, int] = {}
        self.states: dict[Path, tuple[str, str, str]] = {}
        root = paths.PROJECTS
        for path in root.glob("*/*.jsonl") if root.is_dir() else []:
            try:
                self.read_to[path] = path.stat().st_size
            except OSError:
                continue
        folder = paths.SESSION_FILES
        for path in folder.glob("*.json") if folder.is_dir() else []:
            state = self._state(path)
            if state:
                self.states[path] = state

    def watch_paths(self) -> list[tuple[Path, int]]:
        """The transcripts' folders (and a new one as it is made), and the running sessions'."""
        return [(paths.PROJECTS, 1), (paths.SESSION_FILES, 0)]

    def changes(self, path: Path, kind: str) -> list[tuple[str, str]]:
        if path.suffix == ".jsonl" and path.parent.parent == paths.PROJECTS:
            return self._transcript(path, kind)
        if path.suffix == ".json" and path.parent == paths.SESSION_FILES:
            return self._running(path, kind)
        return []

    def _transcript(self, path: Path, kind: str) -> list[tuple[str, str]]:
        sid = path.stem
        if kind == "deleted":
            self.read_to.pop(path, None)
            return [(sid, "changed")]
        try:
            size = path.stat().st_size
        except OSError:
            return []
        start = self.read_to.get(path, 0 if kind == "created" else max(0, size - MOST_READ))
        if size < start:
            # Rewritten shorter: whatever it says now, it is not what was read.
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
        if any(_said(line) for line in added[:whole].splitlines()):
            return [(sid, "message")]
        return [(sid, "changed")] if kind == "created" else []

    def _state(self, path: Path) -> tuple[str, str, str] | None:
        try:
            data: Any = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not data.get("sessionId"):
            return None
        return str(data["sessionId"]), str(data.get("status") or ""), str(data.get("name") or "")

    def _running(self, path: Path, kind: str) -> list[tuple[str, str]]:
        if kind == "deleted":
            gone = self.states.pop(path, None)
            return [(gone[0], "closed")] if gone else []
        state = self._state(path)
        if state is None:
            return []  # written half: the next change says it whole
        was = self.states.get(path)
        self.states[path] = state
        if was is None or was[0] != state[0]:
            return [(state[0], "opened")]
        if was[1] != state[1]:
            return [(state[0], "status")]
        return [(state[0], "changed")] if was[2] != state[2] else []

    def live_pids(self) -> dict[str, int]:
        """The open sessions whose process runs, by session id."""
        return {
            str(d["sessionId"]): int(d["pid"])
            for d in live.session_files()
            if d.get("sessionId") and isinstance(d.get("pid"), int)
        }
