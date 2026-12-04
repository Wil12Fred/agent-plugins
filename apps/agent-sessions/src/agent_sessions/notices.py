"""What the operator is told in the control channel when a worker cannot be used."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from logging import Logger, getLogger
from typing import Any

from agent_sessions.ports import Channel, Outcome
from agent_sessions.texts import Texts

WAITING_LIMIT = 3600.0
"""The longest a waiting worker's next notice is held back, in seconds."""
SHOWN = 5
"""Items named in one notice; the rest are counted."""


@dataclass
class Episode:
    """A worker waiting for a person, from when it is seen until it is not."""

    reason: str
    told: set[str]
    """Items named or counted so far."""
    last: float
    gap: float
    """Least seconds before saying more; it doubles every time something is said."""


@dataclass
class Notices:
    """Failure notices, each at most once per ``cooldown`` for the same worker and cause; and one
    notice per episode of a worker that waits for a person, more only when more is queued."""

    texts: Texts
    control_channel: Callable[[str], str]
    command: str
    cooldown: float = 300.0
    monotonic: Callable[[], float] = time.monotonic
    logger: Logger = field(default_factory=lambda: getLogger("agent_sessions.notices"))
    _sent: dict[tuple[str, str], float] = field(default_factory=dict)
    _waiting: dict[str, Episode] = field(default_factory=dict)

    def worker_failed(
        self,
        channel: Channel,
        worker: str,
        entries: list[dict[str, Any]],
        outcome: Outcome,
        runtime: Any = None,
    ) -> None:
        """Say which messages were not handed over, why, and what to do about that cause."""
        values = self._values(worker, outcome, runtime)
        if not entries:
            text = self.texts("failed_worker", **values)
        else:
            text = self.texts("failed_items", items=self._named(channel, entries), **values)
        notice, now = (worker, str(outcome.reason)), self.monotonic()
        last = self._sent.get(notice)
        if last is not None and now - last < self.cooldown:
            return
        if self._post(channel, text):  # only a notice that arrived silences the next one
            self._sent[notice] = now

    def worker_waiting(
        self,
        channel: Channel,
        worker: str,
        entries: list[dict[str, Any]],
        outcome: Outcome,
        runtime: Any = None,
    ) -> None:
        """Say what is queued behind something only a person can clear, and that it will be
        delivered by itself. Without this the queue grew in silence behind an open dialog."""
        keys, now = {_key(e) for e in entries}, self.monotonic()
        episode = self._waiting.get(worker)
        if episode is not None:
            news = keys - episode.told or episode.reason != outcome.reason
            if not news or now - episode.last < episode.gap:
                return
        text = self.texts(
            "worker_waiting",
            count=len(entries),
            items=self._named(channel, entries),
            **self._values(worker, outcome, runtime),
        )
        if self._post(channel, text):
            gap = min(episode.gap * 2, WAITING_LIMIT) if episode else self.cooldown
            self._waiting[worker] = Episode(str(outcome.reason), keys, now, gap)

    def cleared(self, worker: str) -> None:
        """The worker no longer waits for anybody: the next time is another episode."""
        self._waiting.pop(worker, None)

    def forget(self, worker: str) -> None:
        """The worker received something: a later failure is news, whatever its cause."""
        self._sent = {k: at for k, at in self._sent.items() if k[0] != worker}

    def unsaved(self, channel: Channel, why: str) -> bool:
        """Say that the queue is only in memory; ``True`` when it was said."""
        return self._post(channel, self.texts("state_unsaved", why=why))

    def _post(self, channel: Channel, text: str) -> bool:
        where = self.control_channel(channel.key)
        if not where:
            return False
        try:
            channel.post(where, text)
        except Exception as exc:  # noqa: BLE001 - the original failure remains in the ledger
            self.logger.error("worker notice failed: %s", exc)
            return False
        return True

    def _values(self, worker: str, outcome: Outcome, runtime: Any) -> dict[str, str]:
        say = self.texts.say
        return {
            "worker": worker,
            "why": say(outcome.reason, runtime, command=self.command),
            "advice": say(outcome.advice, runtime, command=self.command)
            or self.texts("advice", command=self.command),
        }

    def _named(self, channel: Channel, entries: list[dict[str, Any]]) -> str:
        named = ", ".join(_label(channel, e) for e in entries[:SHOWN])
        if len(entries) > SHOWN:
            named += self.texts("more", count=len(entries) - SHOWN)
        return named


def _key(entry: dict[str, Any]) -> str:
    """One queued prompt, not its item: two replies in a thread are two."""
    return f"{entry.get('key')}:{entry.get('ts')}:{entry.get('queued_at')}"


def _label(channel: Channel, entry: dict[str, Any]) -> str:
    key = str(entry.get("key", "?"))
    link = str(entry.get("permalink") or "").strip()
    return channel.hyperlink(link, key) if link else key
