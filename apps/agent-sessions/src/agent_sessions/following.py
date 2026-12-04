"""Following a turn that outlived the wait: its message is kept up to date, then answered.

A dispatch waits a few minutes. A session may work for an hour; "still working" was then the
last thing anybody saw, and asking again was the only way to know how it went. The message
that says so is edited with each thing the session says, and the final answer is a new message
(an edit raises no notification).

Only for engines with a ``turn`` (see :class:`agent_sessions.ports.Engine`). What is followed is in
memory: after a restart of the service, the bare id in the thread answers as always.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from logging import Logger, getLogger

from agent_sessions.ports import Engine, Turn
from agent_sessions.sessions import Sessions

Write = Callable[[str], None]
LIVENESS_EVERY = 6
"""Reads between two questions of whether the session is still open (they cost more)."""


def clock(stamp: str) -> str:
    """An ISO time as a local time of day."""
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return "?"


@dataclass(frozen=True, eq=False)
class _Following:
    engine: Engine
    full: str
    key: tuple[str, str]
    show: Write
    finish: Write


@dataclass
class Follower:
    """Follows at most one turn per session and place: the newest asked for."""

    sessions: Sessions
    start: Callable[[Callable[[], object], str], None]
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    logger: Logger = field(default_factory=lambda: getLogger("agent_sessions.following"))
    _newest: dict[tuple[str, str], _Following] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def turn(self, sid: str) -> Turn | None:
        """The session's newest turn, when its engine can tell."""
        found = self.sessions.owner(sid)
        return self._read(*found) if found else None

    def _read(self, engine: Engine, full: str, turn: str = "") -> Turn | None:
        read = getattr(engine, "turn", None)
        if read is None:
            return None
        try:
            return read(full, turn)  # type: ignore[no-any-return]
        except Exception as exc:  # noqa: BLE001 - a plugin that raises has told nothing
            self.logger.error("cannot read the turn of %s: %s", full[:8], exc)
            return None

    def after(
        self, sid: str, before: Turn | None, answer: str, place: str, show: Write, finish: Write
    ) -> bool:
        """Follow what a dispatch left running; ``True`` when something is followed.

        ``before`` is the turn there was when it was sent. One that ended between the wait and
        now is answered at once: it is neither running nor in ``answer``.
        """
        found = self.sessions.owner(sid)
        now = self._read(*found) if found else None
        if found is None or now is None:
            return False
        if not now.running:
            ended = before is None or (before.id, before.running) != (now.id, False)
            if ended and now.text and now.text not in answer:
                self._write(finish, now.text)
            return False
        engine, full = found
        mine = _Following(engine, full, (full, place), show, finish)
        with self._lock:
            self._newest[mine.key] = mine
        self.start(lambda: self._follow(mine, now), "agent-sessions-follow")
        return True

    def _follow(self, mine: _Following, turn: Turn) -> None:
        texts, settings = self.sessions.texts, self.sessions.settings
        deadline = self.monotonic() + settings["follow_limit"]
        shown, reads = "", 0
        while self.monotonic() < deadline:
            if turn.text and turn.text != shown:
                shown = turn.text
                self._write(mine.show, texts("following", when=clock(turn.at), note=shown))
            self.sleep(settings["follow_seconds"])
            reads += 1
            if self._newest.get(mine.key) is not mine:
                return  # asked again: the newer message is the one kept up to date
            found = self._read(mine.engine, mine.full, turn.id)
            if found is None:
                continue  # unreadable now; the limit ends it
            turn = found
            if not turn.running:
                self._write(mine.finish, turn.text or texts("followed_empty"))
                return self._forget(mine)
            if reads % LIVENESS_EVERY == 0 and not mine.engine.live_pid(mine.full):
                self._write(mine.show, texts("followed_closed", note=shown))
                return self._forget(mine)
        self._write(mine.show, texts("followed_long", note=shown, short=mine.full[:8]))
        return self._forget(mine)

    def _forget(self, mine: _Following) -> None:
        with self._lock:
            if self._newest.get(mine.key) is mine:
                del self._newest[mine.key]

    def _write(self, write: Write, text: str) -> None:
        try:
            write(text)
        except Exception as exc:  # noqa: BLE001 - the next one may go through
            self.logger.error("cannot update the followed message: %s", exc)
