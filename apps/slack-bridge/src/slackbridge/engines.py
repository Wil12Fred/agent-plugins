"""The agent engines this gateway can talk to, discovered as plugins.

An engine is any installed package with an entry point in the ``slackbridge.engines`` group
whose object satisfies :class:`Engine`. The gateway never imports one by name: installing a
package adds an engine, uninstalling it removes it.
"""

from __future__ import annotations

from functools import lru_cache
from importlib.metadata import EntryPoint, entry_points
from logging import getLogger
from pathlib import Path
from typing import Any, Protocol

logger = getLogger(__name__)

GROUP = "slackbridge.engines"


class Engine(Protocol):
    """What the gateway needs from an agent engine."""

    key: str
    """Its name, as in ``--engine`` and the ``engine`` field of its rows."""
    order: int
    """Lower is asked first; the lowest without a wake word opens new conversations."""
    wake_word: str
    """First word of a message that asks for this engine; ``""`` when none does."""

    def resolve(self, sid: str) -> str | None: ...
    def find_token(self, text: str) -> str | None: ...
    def last_response(self, sid: str) -> str: ...
    def live_pid(self, sid: str) -> int | None: ...
    def dispatch(
        self, sid: str, instruction: str, *, wait: int, fork: bool = False, suffix: str = ""
    ) -> str: ...
    def rows(
        self, *, project: Path | None, all_projects: bool, limit: int, include_closed: bool
    ) -> list[dict[str, Any]]: ...
    def interrupt(self, pid: int) -> tuple[bool, str]: ...
    def close(self, pid: int) -> tuple[bool, str]: ...
    def archive(self, sid: str) -> str: ...
    def start(
        self, prompt: str, cwd: Path, *, model: str = "", terminal: str = "auto", suffix: str = ""
    ) -> tuple[str | None, str, str | None]:
        """``(session id, where, answer)``; ``answer`` is ``None`` when it arrives later."""
        ...

    def healthy(self) -> bool: ...


def load(points: list[EntryPoint]) -> tuple[Engine, ...]:
    """The engines behind ``points``; one that does not load is reported, not fatal."""
    found: list[Engine] = []
    for point in points:
        try:
            found.append(point.load())
        except Exception as exc:  # noqa: BLE001 - one broken plugin must not stop the gateway
            logger.error("engine %r does not load: %s", point.name, exc)
    return tuple(sorted(found, key=lambda e: e.order))


@lru_cache(maxsize=1)
def installed() -> tuple[Engine, ...]:
    return load(list(entry_points(group=GROUP)))


def owner(sid: str) -> tuple[Engine, str] | None:
    """The engine that knows ``sid``, and the full id."""
    for engine in installed():
        full = engine.resolve(sid)
        if full:
            return engine, full
    return None


def find_token(text: str) -> str | None:
    """The first token of ``text`` that some engine recognises as a session id."""
    return next((t for e in installed() if (t := e.find_token(text))), None)


def for_prompt(prompt: str) -> tuple[Engine, str] | None:
    """The engine a new conversation is for, and the prompt without its wake word.

    ``<wake word> <text>`` selects that engine; the bare word is a question about it, not an
    instruction for it, and goes to the default engine like any other text.
    """
    head, _, rest = prompt.strip().partition(" ")
    word, body = head.lower().rstrip(":,"), rest.strip()
    for engine in installed():
        if engine.wake_word and engine.wake_word == word and body:
            return engine, body
    default = next((e for e in installed() if not e.wake_word), None)
    return (default, prompt.strip()) if default else None
