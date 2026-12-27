"""Followed alerts, worker records and the pending queue, as one JSON file.

``{"alerts": {message: {...}}, "workers": {name: record}, "pending": {name: [{...}]}}``, and
``"launched": {name: epoch}`` once a worker was started, and ``"instances": {name: profile}``
once a session was started by name from a profile (``"engines": {name: engine}`` when it was
started on an engine of its own choosing), so a restart keeps them all. A worker's
record is its runtime's own and opaque here; a plain string is the oldest form, the bare
session id.

Two processes write it: the service, and a command that restarts a worker. Every change is
read-modify-write under an exclusive ``flock`` on a sidecar ``.lock`` file, as the ledger's are.
Rewriting the file from memory, the service used to undo the record a restart had just stored,
and the worker then looked like somebody else's session.

Starting a worker is decided and done under a second, per-worker lock (:meth:`worker_lock`),
and the time it was launched is kept here: a command that starts a worker and the service
that hands it work are two processes, and each must see the other's launch, or both start it,
or one takes the other's fresh worker for a dead one.

A change that cannot be saved is kept in memory, which is then the authority until a save
succeeds: read back from the old file, a prompt already handed over would go out again every
time the queue is drained, and one just queued would be forgotten.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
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
        self._launched: dict[str, float] = {}
        self._instances: dict[str, str] = {}
        self._engines: dict[str, str] = {}
        self._engine_workers: dict[str, dict[str, dict[str, Any]]] = {}
        self._forgotten: set[str] = set()
        """Sessions forgotten here and not saved yet: a read of the file must not bring them
        back."""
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
        launched = {
            name: float(at)
            for name, at in (own.get("launched") or {}).items()
            if isinstance(at, int | float) and not isinstance(at, bool)
        }
        launched |= {n: self._launched[n] for n in self._unsaved_workers if n in self._launched}
        self._launched = launched
        instances = {
            str(name): str(profile)
            for name, profile in (own.get("instances") or {}).items()
            if isinstance(profile, str) and profile
        }
        instances |= {n: self._instances[n] for n in self._unsaved_workers if n in self._instances}
        self._instances = instances
        engines = {
            str(name): str(engine)
            for name, engine in (own.get("engines") or {}).items()
            if isinstance(engine, str) and engine
        }
        engines |= {n: self._engines[n] for n in self._unsaved_workers if n in self._engines}
        self._engines = engines
        self._engine_workers = {
            str(name): {str(engine): dict(record) for engine, record in records.items() if record}
            for name, records in (own.get("worker_engines") or {}).items()
            if isinstance(records, dict)
        }
        self._engine_workers.update(
            {n: self._engine_workers[n] for n in self._unsaved_workers if n in self._engine_workers}
        )
        for name in self._forgotten:
            for table in (
                self._instances,
                self._engines,
                self._workers,
                self._launched,
                self._engine_workers,
            ):
                table.pop(name, None)
        pending = {k: list(v) for k, v in (own.get("pending") or {}).items() if v}
        for name in self._unsaved_queues:
            pending.pop(name, None)
            if self._pending.get(name):
                pending[name] = self._pending[name]
        self._pending = pending
        for name in self._forgotten:
            self._pending.pop(name, None)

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
        self._forgotten.clear()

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
        data = {
            "alerts": self._alerts,
            "workers": self._workers,
            "pending": self._pending,
            # Only once something was launched: a file without it is the shape an older
            # installation reads back after a rollback.
            **({"launched": self._launched} if self._launched else {}),
            **({"instances": self._instances} if self._instances else {}),
            **({"engines": self._engines} if self._engines else {}),
            **({"worker_engines": self._engine_workers} if self._engine_workers else {}),
        }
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
    def worker_record(
        self, name: str, engine: str = "", *, default_engine: str = ""
    ) -> dict[str, Any]:
        """What its runtime recorded for worker ``name`` (empty when nothing)."""
        with self._reading():
            if engine and (records := self._engine_workers.get(name)) is not None:
                return dict(records.get(engine) or {})
            if engine and default_engine and engine != default_engine:
                return {}
            return dict(self._workers.get(name) or {})

    def remember_worker(self, name: str, record: Record, engine: str = "") -> None:
        if not record or self.worker_record(name, engine) == dict(record):
            return
        with self._changing():
            self._workers[name] = dict(record)
            if engine:
                self._engine_workers.setdefault(name, {})[engine] = dict(record)
            self._unsaved_workers.add(name)

    def remember_engine(self, name: str, engine: str) -> None:
        if not engine or self._engines.get(name) == engine:
            return
        with self._changing():
            self._engines[name] = engine
            self._unsaved_workers.add(name)

    def remember_launch(self, name: str) -> None:
        """Worker ``name`` was launched now: every process sees its grace from here."""
        with self._changing():
            self._launched[name] = self._clock()
            self._unsaved_workers.add(name)

    def remember_instance(self, name: str, profile: str, engine: str = "") -> None:
        """Session ``name`` was started by name from ``profile`` (on ``engine``; ``""``: the
        profile's own): it is that profile's from now."""
        if self.instances().get(name) == profile and self.engines().get(name, "") == engine:
            return
        with self._changing():
            self._instances[name] = profile
            if engine:
                self._engines[name] = engine
            else:
                self._engines.pop(name, None)
            self._unsaved_workers.add(name)

    def forget_instance(self, name: str) -> bool:
        """Session ``name`` is no longer one of its profile's: not listed, its record and its
        queue gone. ``False`` when that could not be saved (it is kept, and saved later)."""
        if name not in self.instances():
            return True
        with self._changing():
            self._forgotten.add(name)
            for table in (
                self._instances,
                self._engines,
                self._workers,
                self._launched,
                self._pending,
            ):
                table.pop(name, None)
        return not self.problem

    def reset_worker(self, name: str, *, preserve_record: bool = False) -> None:
        """Forget what a runtime recorded for ``name`` and when it was launched: it is about to
        be started on another engine, whose runtime must not be handed the other's record."""
        with self._changing():
            if not preserve_record:
                self._workers.pop(name, None)
            self._launched.pop(name, None)
            self._unsaved_workers.add(name)

    def engines(self) -> dict[str, str]:
        """``{session: engine}`` of the sessions started by name on an engine of their own."""
        with self._reading():
            return dict(self._engines)

    def instances(self) -> dict[str, str]:
        """``{session: profile}`` of the sessions started by name from a profile."""
        with self._reading():
            return dict(self._instances)

    def since_launch(self, name: str) -> float | None:
        """Seconds since worker ``name`` was last launched, by anybody; ``None`` when never."""
        with self._reading():
            at = self._launched.get(name)
        return None if at is None else self._clock() - at

    def profile_lock(self, name: str) -> AbstractContextManager[bool]:
        """Held around counting a profile's sessions and starting one: its own file, which no
        session's lock can share (``profile`` sessions are named ``<profile>-<more>``)."""
        return self.worker_lock(name, kind="profile")

    @contextmanager
    def worker_lock(self, name: str, *, wait: bool = True, kind: str = "worker") -> Iterator[bool]:
        """Held around deciding whether to start worker ``name`` and starting it.

        The service takes it for every hand-over, and a command for every start or restart:
        two processes deciding at once both see the worker stopped and both start it. Yields
        whether it is held. With ``wait=False`` (the service, which must not stall every other
        worker behind one restart) it yields ``False`` at once when another process holds it,
        and the caller keeps its prompt queued. A lock file that cannot be opened at all is
        logged and the caller goes on (``True``), as with an unsaved change: a worker that is
        never started for want of a lock file is an alert nobody receives.
        """
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
        handle: TextIO | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(  # noqa: SIM115 - held until the caller's block ends
                self.path.with_name(f"{self.path.name}.{kind}-{safe}.lock"), "a"
            )
            fcntl.flock(handle, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if handle is not None:
                handle.close()
            yield False
            return
        except OSError as exc:
            if handle is not None:
                handle.close()
                handle = None
            self._logger.warning("worker %r: not locked, going ahead: %s", name, exc)
        try:
            yield True
        finally:
            if handle is not None:
                handle.close()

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
