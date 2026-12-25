"""What changed in the sessions, as it happens: one event for each session that changed.

The files stay the truth: each engine says which folders to hear (``watch_paths``) and what a
change in one of them means (``changes``); the row an event carries is built by the same code as
the listing, so the two never disagree. A session that ends is heard from the kernel too
(``pidfd_open``): one killed may leave its state file behind. Nothing is stored, and no timer of
the system runs: the loop lives as long as whoever listens.
"""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agent_sessions import watching
from agent_sessions.ports import Engine
from agent_sessions.sessions import Sessions

DEBOUNCE = 0.25
"""Seconds a session's changes are gathered into one event: a turn appends many records."""
LOOK_EVERY = 1.0
"""Seconds between looks when the kernel cannot tell (no inotify, or a process with no pidfd)."""
WEIGHT = {"closed": 5, "opened": 5, "status": 4, "message": 3, "changed": 2}
"""Of several changes gathered for one session, the event says the weightiest."""
RESYNC = "resync"

Emit = Callable[[dict[str, Any]], None]


def _engines(sessions: Sessions) -> list[Engine]:
    return [e for e in sessions.engines() if callable(getattr(e, "watch_paths", None))]


def told(sessions: Sessions, engine: Engine, sid: str, change: str) -> dict[str, Any] | None:
    """The event a change is, or ``None`` when these sessions are a client's and the session
    is another project's: its id and when it changes are not the client's to know either."""
    row = sessions.row_of(engine, sid)
    if row is None and sessions.scope is not None:
        return None
    return {"change": change, "sid": sid, "engine": engine.key, "row": row}


class Follower:
    """Hears every engine that can be heard, and says what changed through ``emit``."""

    def __init__(self, sessions: Sessions, emit: Emit, *, kernel: bool = True) -> None:
        self.sessions = sessions
        self.emit = emit
        self.engines = _engines(sessions)
        self.owners: list[tuple[Path, Engine]] = []
        specs: list[watching.Watched] = []
        for engine in self.engines:
            for path, depth in engine.watch_paths():  # type: ignore[attr-defined]
                specs.append(watching.Watched(Path(path), int(depth)))
                self.owners.append((Path(path), engine))
        self.source = watching.source(specs, kernel=kernel)
        self.pidfds: dict[int, tuple[Engine, str]] = {}
        self.polled: dict[tuple[str, str], tuple[Engine, int]] = {}
        self.pending: dict[tuple[str, str], tuple[Engine, str]] = {}
        self.due: float | None = None
        self._track()

    @property
    def how(self) -> str:
        return self.source.how

    def _owner(self, path: Path) -> Engine | None:
        best: tuple[int, Engine] | None = None
        for root, engine in self.owners:
            if path == root or root in path.parents:
                depth = len(root.parts)
                if best is None or depth > best[0]:
                    best = (depth, engine)
        return best[1] if best else None

    def _track(self) -> None:
        """Hear the end of each open session's process: from the kernel where it can tell."""
        held = {sid for _engine, sid in self.pidfds.values()} | {s for _k, s in self.polled}
        for engine in self.engines:
            pids = getattr(engine, "live_pids", None)
            if pids is None:
                continue
            for sid, pid in pids().items():
                if sid in held:
                    continue
                try:
                    fd = os.pidfd_open(pid)  # type: ignore[attr-defined,unused-ignore]
                except (AttributeError, OSError):
                    self.polled[(engine.key, sid)] = (engine, pid)
                    continue
                self.pidfds[fd] = (engine, sid)

    def _add(self, engine: Engine, sid: str, change: str) -> None:
        key = (engine.key, sid)
        was = self.pending.get(key)
        if was is None or WEIGHT.get(change, 0) > WEIGHT.get(was[1], 0):
            self.pending[key] = (engine, change)
        if self.due is None:
            self.due = time.monotonic() + DEBOUNCE

    def step(self, timeout: float) -> None:
        """Wait at most ``timeout`` for something, then say what is due."""
        if self.due is not None:
            timeout = min(timeout, max(0.0, self.due - time.monotonic()))
        if self.polled or self.source.fileno() is None:
            timeout = min(timeout, LOOK_EVERY)
        changes, ready = watching.wait(self.source, timeout, list(self.pidfds))
        opened = False
        for path, kind in changes:
            if kind == watching.OVERFLOW:
                self.pending.clear()
                self.due = None
                self.emit({"change": RESYNC})
                continue
            engine = self._owner(path)
            if engine is None:
                continue
            for sid, change in engine.changes(path, kind):  # type: ignore[attr-defined]
                if change == RESYNC:
                    self.emit({"change": RESYNC})
                    continue
                self._add(engine, sid, change)
                opened = opened or change == "opened"
        for fd in ready:
            engine, sid = self.pidfds.pop(fd)
            os.close(fd)
            self._add(engine, sid, "closed")
        for key, (engine, pid) in list(self.polled.items()):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                del self.polled[key]
                self._add(engine, key[1], "closed")
            except PermissionError:
                pass
        if opened:
            self._track()
        if self.due is not None and time.monotonic() >= self.due:
            self.flush()

    def flush(self) -> None:
        due, self.pending, self.due = self.pending, {}, None
        for (_key, sid), (engine, change) in due.items():
            event = told(self.sessions, engine, sid, change)
            if event is not None:
                self.emit(event)

    def close(self) -> None:
        for fd in self.pidfds:
            with contextlib.suppress(OSError):
                os.close(fd)
        self.pidfds.clear()
        self.source.close()


def follow(
    sessions: Sessions,
    emit: Emit,
    *,
    kernel: bool = True,
    until: Callable[[], bool] = lambda: False,
) -> None:
    """Say ``resync`` (the listing, read whole, is the starting point), then each change, until
    ``until`` says to stop."""
    follower = Follower(sessions, emit, kernel=kernel)
    try:
        emit({"change": RESYNC, "how": follower.how})
        while not until():
            follower.step(LOOK_EVERY)
    finally:
        follower.close()
