"""What the operator is told in the control channel when a worker cannot be used."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from logging import Logger, getLogger
from typing import Any

from gateway.ports import Channel, Outcome
from gateway.texts import Texts

SHOWN = 5
"""Items named in one notice; the rest are counted."""


@dataclass
class Notices:
    """Failure notices, each at most once per ``cooldown`` for the same worker and cause."""

    texts: Texts
    control_channel: Callable[[str], str]
    command: str
    cooldown: float = 300.0
    monotonic: Callable[[], float] = time.monotonic
    logger: Logger = field(default_factory=lambda: getLogger("gateway.notices"))
    _sent: dict[str, float] = field(default_factory=dict)

    def worker_failed(
        self, channel: Channel, worker: str, entries: list[dict[str, Any]], outcome: Outcome
    ) -> None:
        """Say which messages were not handed over, why, and what to do about that cause."""
        where = self.control_channel(channel.key)
        notice = f"{worker}:{outcome.reason}"
        now = self.monotonic()
        last = self._sent.get(notice)
        if not where or (last is not None and now - last < self.cooldown):
            return
        text = self._text(channel, worker, entries, outcome)
        try:
            channel.post(where, text)
            self._sent[notice] = now  # only a notice that arrived silences the next one
        except Exception as exc:  # noqa: BLE001 - the original failure remains in the ledger
            self.logger.error("worker failure notice failed: %s", exc)

    def _text(
        self, channel: Channel, worker: str, entries: list[dict[str, Any]], outcome: Outcome
    ) -> str:
        values = {
            "worker": worker,
            "why": outcome.reason,
            "advice": outcome.advice or self.texts("advice", command=self.command),
        }
        if not entries:
            return self.texts("failed_worker", **values)
        named = ", ".join(_label(channel, e) for e in entries[:SHOWN])
        if len(entries) > SHOWN:
            named += self.texts("more", count=len(entries) - SHOWN)
        return self.texts("failed_items", items=named, **values)


def _label(channel: Channel, entry: dict[str, Any]) -> str:
    key = str(entry.get("key", "?"))
    link = str(entry.get("permalink") or "").strip()
    return channel.hyperlink(link, key) if link else key
