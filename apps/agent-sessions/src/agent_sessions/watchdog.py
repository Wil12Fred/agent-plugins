"""A health probe that tells the control channel when the default engine stops answering.

It probes before announcing, so the start notice is an observation and not an assumption. It
can only report what a running process can see: silence after an expected answer still means
"check the service".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from logging import Logger, getLogger
from typing import Any

from agent_sessions.ports import Engine
from agent_sessions.sessions import Sessions


@dataclass
class Watchdog:
    """Watches the engine new conversations open with, or the first one there is."""

    sessions: Sessions
    say: Callable[[str], Any]
    logger: Logger = field(default_factory=lambda: getLogger("agent_sessions.watchdog"))
    _ok: bool = True

    def engine(self) -> Engine | None:
        return self.sessions.default_engine() or next(iter(self.sessions.engines()), None)

    def begin(self) -> None:
        """Probe once and announce the service with what was seen."""
        engine, texts = self.engine(), self.sessions.texts
        if engine is None:
            self._say(texts("started_none"))
            return
        self._ok = engine.healthy()
        self._say(texts("started_ok" if self._ok else "started_bad", engine=_name(engine)))

    def step(self) -> None:
        """Probe once and report a change, never a repeated state."""
        engine = self.engine()
        if engine is None:
            return
        ok = engine.healthy()
        if ok != self._ok:
            key = "engine_up" if ok else "engine_down"
            self._say(self.sessions.texts(key, engine=_name(engine)))
        self._ok = ok

    def run(self, interval: float, sleep: Callable[[float], None]) -> None:
        try:
            self.begin()
        except Exception:
            self.logger.exception("watchdog start failed")
        while True:
            sleep(interval)
            try:
                self.step()
            except Exception:
                self.logger.exception("watchdog cycle failed")

    def _say(self, text: str) -> None:
        try:
            self.say(text)
        except Exception as exc:  # noqa: BLE001 - the probe must outlive one failed post
            self.logger.error("watchdog post failed: %s", exc)


def _name(engine: Engine) -> str:
    return engine.key.capitalize()
