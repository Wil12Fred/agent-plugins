"""Followed alerts, worker records and the pending queue, as one JSON file.

``{"alerts": {message: {...}}, "workers": {name: record}, "pending": {name: [{...}]}}``, so a
restart keeps all three. A worker's record is its runtime's own and opaque here; a plain
string is the oldest form, the bare session id.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from gateway.items import ItemLedger
from gateway.ports import Message, Record

TRACK_SECONDS = 5 * 24 * 3600
"""Stop following an alert's thread five days after the alert."""


class AlertStore:
    """The file, held in memory and rewritten whole on every change."""

    def __init__(
        self,
        path: Path,
        ledger: ItemLedger,
        seeds: Iterable[Path] = (),
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = path.expanduser()
        self.ledger = ledger
        self._clock = clock
        self._lock = threading.Lock()
        self._alerts: dict[str, dict[str, Any]] = {}
        for seed in seeds:
            self._alerts.update(_read(seed).get("alerts") or {})
        own = _read(self.path)
        self._alerts.update(own.get("alerts") or {})
        self._workers: dict[str, dict[str, Any]] = {
            name: (value if isinstance(value, dict) else {"sid": value})
            for name, value in (own.get("workers") or {}).items()
            if value
        }
        self._pending: dict[str, list[dict[str, Any]]] = {
            k: list(v) for k, v in (own.get("pending") or {}).items() if v
        }

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        data = {"alerts": self._alerts, "workers": self._workers, "pending": self._pending}
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.path)

    # --- tracked alerts -------------------------------------------------------
    def _expired(self, message: str, alert: dict[str, Any], limit: float) -> bool:
        return _age(message, alert, self._clock()) > limit

    def track(
        self, message: str, ticket: str | None, follow: float = TRACK_SECONDS, at: float = 0.0
    ) -> None:
        """Remember an alert so replies in its thread are routed for ``follow`` seconds."""
        entry: dict[str, Any] = {"ticket": ticket, "follow": follow}
        if at:
            entry["at"] = at
        with self._lock:
            for old, alert in list(self._alerts.items()):
                if self._expired(old, alert, _follow(alert)):
                    del self._alerts[old]
            self._alerts[message] = entry
            self._save()

    def admit(
        self, message: Message, *, kind: str, ticket: str | None, permalink: str, follow: float
    ) -> bool:
        """Record a top-level item in the ledger and track its thread; ``True`` = dispatch it.

        An item this store already tracked, expired or not, own file or seed, predates the
        ledger and was dispatched then: it is migrated into the ledger as known.
        """
        with self._lock:
            known = message.id in self._alerts
        fresh = self.ledger.admit(
            channel=message.channel,
            ts=message.id,
            kind=kind,
            ticket=ticket,
            permalink=permalink,
            known=known,
        )
        self.track(message.id, ticket, follow, message.at)
        return fresh

    def get(self, thread: str, follow: float | None = None) -> dict[str, Any] | None:
        """The tracked alert of ``thread``, or ``None`` (also when it has expired)."""
        with self._lock:
            alert = self._alerts.get(thread)
            if alert is None:
                return None
            limit = follow if follow is not None else _follow(alert)
            return None if self._expired(thread, alert, limit) else dict(alert)

    # --- worker records -------------------------------------------------------
    def worker_record(self, name: str) -> dict[str, Any]:
        """What its runtime recorded for worker ``name`` (empty when nothing)."""
        with self._lock:
            return dict(self._workers.get(name) or {})

    def remember_worker(self, name: str, record: Record) -> None:
        with self._lock:
            if record and self._workers.get(name) != dict(record):
                self._workers[name] = dict(record)
                self._save()

    # --- the pending queue ----------------------------------------------------
    def enqueue(self, name: str, entry: dict[str, Any]) -> None:
        """Append a prompt for worker ``name``; it survives a restart."""
        with self._lock:
            self._pending.setdefault(name, []).append(entry)
            self._save()

    def pending(self, name: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._pending.get(name, [])]

    def pending_names(self) -> list[str]:
        with self._lock:
            return sorted(n for n, queue in self._pending.items() if queue)

    def take(self, name: str, count: int) -> None:
        """Drop the first ``count`` queued prompts of ``name`` (they were handed over)."""
        with self._lock:
            rest = self._pending.get(name, [])[count:]
            if rest:
                self._pending[name] = rest
            else:
                self._pending.pop(name, None)
            self._save()


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _follow(alert: dict[str, Any]) -> float:
    return float(alert.get("follow") or TRACK_SECONDS)


def _age(message: str, alert: dict[str, Any], now: float) -> float:
    try:
        return now - float(alert.get("at") or message)
    except ValueError:
        return 0.0
