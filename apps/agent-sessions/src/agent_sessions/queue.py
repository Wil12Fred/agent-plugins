"""Followed alerts, worker records and the pending queue, as one JSON file.

``{"alerts": {message: {...}}, "workers": {name: record}, "pending": {name: [{...}]}}``, so a
restart keeps all three. A worker's record is its runtime's own and opaque here; a plain
string is the oldest form, the bare session id.

Two processes write it: the service, and a command that restarts a worker. Every change is
read-modify-write under an exclusive ``flock`` on a sidecar ``.lock`` file, as the ledger's are.
Rewriting the file from memory, the service used to undo the record a restart had just stored,
and the worker then looked like somebody else's session.

A change that cannot be saved is kept in memory, which is then the authority until a save
succeeds: read back from the old file, a prompt already handed over would go out again every
time the queue is drained, and one just queued would be forgotten.
"""

from __future__ import annotations

import fcntl
import json
import os
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from logging import getLogger
from pathlib import Path
from typing import Any, TextIO

from agent_sessions.items import ItemLedger
from agent_sessions.ports import Message, Record

TRACK_SECONDS = 5 * 24 * 3600
"""Stop following an alert's thread five days after the alert."""


class AlertStore:
    """The file, and what was last read of it."""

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
        self._workers: dict[str, dict[str, Any]] = {}
        self._pending: dict[str, list[dict[str, Any]]] = {}
        self.problem = ""
        """Why the last change is only in memory; ``""`` when the file holds everything."""
        self._unsaved_workers: set[str] = set()
        self._unsaved_queues: set[str] = set()
        """What this store changed and could not save. It answers for that and for nothing else:
        a command whose save failed would otherwise write back queues the service has emptied."""
        self._logger = getLogger("agent_sessions.state")
        for seed in seeds:
            self._alerts.update((_read(seed) or {}).get("alerts") or {})
        self._refresh()

    def _refresh(self) -> None:
        """Take in what the file holds now; keep what is known when it cannot be read."""
        own = _read(self.path)
        if own is None:
            return
        self._alerts.update(own.get("alerts") or {})
        workers = {
            name: (value if isinstance(value, dict) else {"sid": value})
            for name, value in (own.get("workers") or {}).items()
            if value
        }
        # Somebody else's record is news even while ours cannot be written.
        workers |= {n: self._workers[n] for n in self._unsaved_workers}
        self._workers = workers
        pending = {k: list(v) for k, v in (own.get("pending") or {}).items() if v}
        for name in self._unsaved_queues:
            pending.pop(name, None)
            if self._pending.get(name):
                pending[name] = self._pending[name]
        self._pending = pending

    @contextmanager
    def _reading(self) -> Iterator[None]:
        with self._lock:
            self._refresh()
            yield

    @contextmanager
    def _changing(self) -> Iterator[None]:
        """Fresh from the file, changed by the caller, written back: one step for everybody.

        Never raises for a file that cannot be written: the change is kept (see above).
        """
        with self._lock:
            handle = self._exclusive()
            try:
                self._refresh()
                yield
                if handle is not None:
                    self._try_save()
            finally:
                if handle is not None:
                    handle.close()

    def _exclusive(self) -> TextIO | None:
        """The lock file, held; ``None``, and the problem noted, when it cannot be."""
        handle: TextIO | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self.path.with_name(self.path.name + ".lock"), "a")  # noqa: SIM115
            fcntl.flock(handle, fcntl.LOCK_EX)
        except OSError as exc:
            if handle is not None:
                handle.close()
            self._unsaved(exc)
            return None
        return handle

    def _try_save(self) -> None:
        try:
            self._save()
        except OSError as exc:
            self._unsaved(exc)
            return
        if self.problem:
            self._logger.warning("state file %s: saved again", self.path)
        self.problem = ""
        self._unsaved_workers.clear()
        self._unsaved_queues.clear()

    def _unsaved(self, exc: OSError) -> None:
        if not self.problem:  # once: it is tried again with every change and every drain
            self._logger.error("state file %s: not saved, kept in memory: %s", self.path, exc)
        self.problem = f"{self.path}: {exc}"

    def flush(self) -> None:
        """Try again to save what could not be."""
        if self.problem:
            with self._changing():
                pass

    def _save(self) -> None:
        data = {"alerts": self._alerts, "workers": self._workers, "pending": self._pending}
        # Not mkstemp: its mode would take the file away from whoever could read it before.
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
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
        with self._changing():
            for old, alert in list(self._alerts.items()):
                if self._expired(old, alert, _follow(alert)):
                    del self._alerts[old]
            self._alerts[message] = entry

    def admit(
        self, message: Message, *, kind: str, ticket: str | None, permalink: str, follow: float
    ) -> bool:
        """Record a top-level item in the ledger and track its thread; ``True`` = dispatch it.

        An item this store already tracked, expired or not, own file or seed, predates the
        ledger and was dispatched then: it is migrated into the ledger as known.
        """
        with self._reading():
            known = message.id in self._alerts
        try:
            fresh = self.ledger.admit(
                channel=message.channel,
                ts=message.id,
                kind=kind,
                ticket=ticket,
                permalink=permalink,
                known=known,
            )
        except OSError as exc:
            # Handed over unrecorded: a catch-up may send it twice, but nobody loses it.
            self._logger.error("ledger %s: item not recorded: %s", self.ledger.path, exc)
            fresh = not known
        self.track(message.id, ticket, follow, message.at)
        return fresh

    def get(self, thread: str, follow: float | None = None) -> dict[str, Any] | None:
        """The tracked alert of ``thread``, or ``None`` (also when it has expired)."""
        with self._reading():
            alert = self._alerts.get(thread)
            if alert is None:
                return None
            limit = follow if follow is not None else _follow(alert)
            return None if self._expired(thread, alert, limit) else dict(alert)

    # --- worker records -------------------------------------------------------
    def worker_record(self, name: str) -> dict[str, Any]:
        """What its runtime recorded for worker ``name`` (empty when nothing)."""
        with self._reading():
            return dict(self._workers.get(name) or {})

    def remember_worker(self, name: str, record: Record) -> None:
        if not record or self.worker_record(name) == dict(record):
            return
        with self._changing():
            self._workers[name] = dict(record)
            self._unsaved_workers.add(name)

    # --- the pending queue ----------------------------------------------------
    def enqueue(self, name: str, entry: dict[str, Any]) -> None:
        """Append a prompt for worker ``name``; it survives a restart."""
        with self._changing():
            self._pending.setdefault(name, []).append(entry)
            self._unsaved_queues.add(name)

    def pending(self, name: str) -> list[dict[str, Any]]:
        with self._reading():
            return [dict(e) for e in self._pending.get(name, [])]

    def pending_names(self) -> list[str]:
        with self._reading():
            return sorted(n for n, queue in self._pending.items() if queue)

    def take(self, name: str, count: int) -> None:
        """Drop the first ``count`` queued prompts of ``name`` (they were handed over)."""
        with self._changing():
            self._unsaved_queues.add(name)
            rest = self._pending.get(name, [])[count:]
            if rest:
                self._pending[name] = rest
            else:
                self._pending.pop(name, None)


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _follow(alert: dict[str, Any]) -> float:
    return float(alert.get("follow") or TRACK_SECONDS)


def _age(message: str, alert: dict[str, Any], now: float) -> float:
    try:
        return now - float(alert.get("at") or message)
    except ValueError:
        return 0.0
