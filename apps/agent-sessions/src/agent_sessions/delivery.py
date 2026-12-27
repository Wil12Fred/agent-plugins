"""Handing prompts to workers: queue, grace, drain, failure notices, ensure on start.

Every event is queued first and the whole queue of its worker is delivered as one prompt, in
order. What cannot be delivered now (a busy worker, a launch moments ago) stays queued and the
drainer offers it again; the queue is persisted, so it survives a restart. A conflict is such a
case (nothing was typed, and a person can clear it). Only what a runtime **answers** as an error
drops the queue. One that raises has answered nothing:
the queue is kept and offered again, at growing intervals (delivery is then at least once).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from logging import Logger, getLogger
from threading import Lock
from typing import Any

from agent_sessions import items
from agent_sessions.alerts import ALERT, AlertEvent
from agent_sessions.notices import Notices
from agent_sessions.ports import Channel, Outcome
from agent_sessions.prompts import Prompts
from agent_sessions.queue import AlertStore
from agent_sessions.routes import Routes, Worker

RETRY_FIRST, RETRY_LIMIT = 30.0, 900.0
"""Seconds before a runtime that raised is asked again: the first wait, and the longest."""


WAITS = frozenset({"busy", "idle", "conflict"})
"""Answers that keep the prompt queued: nothing was typed, so nothing is lost by waiting."""


@dataclass
class Delivery:
    """The hand-over to every route's worker."""

    routes: Routes
    store: AlertStore
    prompts: Prompts
    notices: Notices
    channels: Callable[[], tuple[Channel, ...]]
    grace: float = 20.0
    clock: Callable[[], float] = time.time
    monotonic: Callable[[], float] = time.monotonic
    logger: Logger = field(default_factory=lambda: getLogger("agent_sessions.alerts"))
    _lock: Lock = field(default_factory=Lock)
    """One hand-over at a time: two alerts arriving together must not start two workers."""
    _launched: dict[str, float] = field(default_factory=dict)
    _crashed: dict[str, tuple[float, float]] = field(default_factory=dict)
    """By worker whose runtime raised: when to ask it again, and the interval after that."""
    _unsaved_told: bool = False

    # --- one event ------------------------------------------------------------
    def dispatch(self, event: AlertEvent, channel: Channel) -> str:
        """Queue ``event`` for its route's worker and deliver the queue if it can be.

        Returns the outcome's action when it was handed over, ``queued`` when it waits,
        ``error`` when it failed.
        """
        route = self.routes.find(event.channel, channel.key)
        if route is None:
            why = "no route for the channel"
            self.logger.error("alert %s in %s: no route watches it", event.kind, event.channel)
            self._record_failure(event.kind, event.key, why)
            return "error"
        worker = self.routes.workers(
            self.store.instances(), self.store.engines()
        ).get(route.session, route.worker)
        with self._lock:
            self.store.enqueue(worker.session, self._entry(event, channel))
            with self.store.worker_lock(worker.session, wait=False) as held:
                done = self._deliver(worker) if held else self._elsewhere(worker.session)
            self._tell_unsaved()
            return done

    def _entry(self, event: AlertEvent, channel: Channel) -> dict[str, Any]:
        return {
            "key": event.key,
            "kind": event.kind,
            "ticket": event.ticket,
            "channel": event.channel,
            "ts": event.id,
            "thread_ts": event.thread,
            "permalink": channel.link(event.channel, event.id, event.thread),
            "prompt": self.prompts.build(event, channel),
            "queued_at": self.clock(),
            "source": channel.key,
        }

    def drain(self) -> dict[str, str]:
        """Offer every queued prompt to its worker once; ``{worker: outcome}``."""
        workers = self.routes.workers(self.store.instances(), self.store.engines())
        out: dict[str, str] = {}
        with self._lock:
            self.store.flush()
            self._tell_unsaved()
        for name in self.store.pending_names():
            route = workers.get(name)
            if route is None:
                self.logger.error("pending prompts for %r, which no route names: kept", name)
                continue
            with self._lock, self.store.worker_lock(name, wait=False) as held:
                out[name] = self._deliver(route) if held else self._elsewhere(name)
        return out

    def ensure(self) -> dict[str, str]:
        """On start: bring up every enabled worker that is not running. A disabled one is not
        started, nor looked at, and neither is one of several sessions of a profile: each is
        up only when somebody asks for it by name.

        One that cannot be used is announced now: as a log line only, the first notice once
        came eight hours later, with the alert nobody received.
        """
        out: dict[str, str] = {}
        for name, planned in self.routes.workers(self.store.instances()).items():
            route = self._running_route(planned) or planned
            if not route.enabled or route.by_name:
                continue
            with self._lock, self.store.worker_lock(name, wait=False) as held:
                if not held:
                    out[name] = self._elsewhere(name)
                    continue
                outcome, _ = self._ask(route, "ensure")
                self._remember(route, outcome)
                if not outcome.ok:
                    self._notify(route, [], outcome)
            self.logger.info("worker %r on start: %s — %s", name, outcome.action, outcome.reason)
            out[name] = outcome.action
        return out

    def _running_route(self, planned: Worker) -> Worker | None:
        """Return the engine that already owns a session, if any.

        A persisted engine is only a hint: a worker may have been stopped, or a process may
        have been started on the other engine. Inspecting every engine under the worker lock
        keeps a relaunch from creating a second conversation.
        """
        profile = self.routes.profiles.get(planned.profile)
        if profile is None:
            return None
        for engine in profile.engines:
            candidate = profile.instance(planned.session, engine)
            record = self.store.worker_record(
                planned.session,
                engine,
                default_engine=profile.engine,
            )
            try:
                state = candidate.runtime.inspect(candidate.spec, record)
            except Exception as exc:  # noqa: BLE001 - one engine must not stop the service
                self.logger.warning(
                    "worker %r: could not inspect %s while choosing an engine: %s",
                    planned.session,
                    engine,
                    exc,
                )
                continue
            if state.action in {"inject", "idle", "busy", "conflict"}:
                return replace(
                    candidate,
                    via=planned.via,
                    enabled=planned.enabled,
                    by_name=planned.by_name,
                    engine_reason=planned.engine_reason,
                )
        return None

    # --- the hand-over --------------------------------------------------------
    def _deliver(self, route: Worker) -> str:
        """Hand every queued prompt of the route's worker over. The caller holds the lock."""
        name = route.session
        entries = self.store.pending(name)
        if not entries:
            return "empty"
        if self.monotonic() < self._crashed.get(name, (0.0, 0.0))[0]:
            return "queued"
        prompt = self.prompts.combine(entries, self._label(entries))
        outcome, crashed = self._ask(route, "deliver", prompt)
        if crashed:
            return self._keep(route, entries, outcome)
        self._crashed.pop(name, None)
        self._remember(route, outcome)
        if outcome.action in WAITS:
            self.logger.info(
                "worker %r %s (%s): %d prompt(s) queued",
                name,
                outcome.action,
                outcome.reason,
                len(entries),
            )
            if outcome.advice or not outcome.ok:
                # Somebody has to do something before the queue can move.
                self._tell(self.notices.worker_waiting, route, entries, outcome)
            else:
                self.notices.cleared(name)
            return "queued"
        self.notices.cleared(name)
        if not outcome.ok:
            self._fail(route, entries, outcome)
            return "error"
        self.store.take(name, len(entries))
        self.notices.forget(name)
        tickets = sorted({str(e["ticket"]) for e in entries if e.get("ticket")})
        self.logger.info(
            "worker %r: %s — %s; delivered %d prompt(s) ticket=%s",
            name,
            outcome.action,
            outcome.reason,
            len(entries),
            ",".join(tickets) or "-",
        )
        return outcome.action

    def _keep(self, route: Worker, entries: list[dict[str, Any]], outcome: Outcome) -> str:
        """The runtime raised: nothing is known, so nothing is dropped. Wait longer each time."""
        _, interval = self._crashed.get(route.session, (0.0, RETRY_FIRST))
        self._crashed[route.session] = (
            self.monotonic() + interval,
            min(interval * 2, RETRY_LIMIT),
        )
        self._tell(self.notices.worker_waiting, route, entries, outcome)
        return "queued"

    def _ask(self, route: Worker, method: str, *args: str) -> tuple[Outcome, bool]:
        """What the runtime answered, and whether it raised instead: a plugin that raises has
        failed, it has not stopped the rest."""
        default = self.routes.profiles.get(route.profile)
        record = self.store.worker_record(
            route.session,
            route.runtime.key,
            default_engine=default.engine if default is not None else "",
        )
        recent = self.recent(route.session)
        try:
            outcome: Outcome = getattr(route.runtime, method)(
                route.spec, record, *args, recent=recent
            )
        except Exception as exc:  # noqa: BLE001 - reported to the operator with its cause
            self.logger.error("worker %r: %s raised: %s", route.session, method, exc)
            return Outcome("error", f"worker failed: {exc}"), True
        return outcome, False

    def _elsewhere(self, name: str) -> str:
        """Another process (a command starting or restarting it) has the worker: wait."""
        self.logger.info("worker %r: another process is starting it; kept queued", name)
        return "queued"

    def recent(self, name: str) -> bool:
        """True right after a launch, when the worker may not be listed yet: this process's
        own, or one a command made (``workers start``, ``workers restart``)."""
        since = self._launched.get(name)
        if since is not None and self.monotonic() - since < self.grace:
            return True
        ago = self.store.since_launch(name)
        return ago is not None and 0 <= ago < self.grace

    def _remember(self, route: Worker, outcome: Outcome) -> None:
        if outcome.record is not None:
            engine = route.runtime.key if route.profile in self.routes.planned else ""
            self.store.remember_worker(route.session, outcome.record, engine)
        if route.profile in self.routes.planned:
            self.store.remember_engine(route.session, route.runtime.key)
        if outcome.launched:
            self._launched[route.session] = self.monotonic()
            self.store.remember_launch(route.session)
        for warning in outcome.warnings:
            self.logger.warning("worker %r: %s", route.session, warning)

    # --- failures -------------------------------------------------------------
    def _fail(self, route: Worker, entries: list[dict[str, Any]], outcome: Outcome) -> None:
        self.logger.error("worker %r: %s: %s", route.session, outcome.action, outcome.reason)
        self._notify(route, entries, outcome)
        for entry in entries:
            self._record_failure(str(entry.get("kind")), str(entry.get("key")), outcome.reason)
        self.store.take(route.session, len(entries))

    def _record_failure(self, kind: str, key: str, why: str) -> None:
        """Mark a top-level item whose hand-over failed, so ``items list`` can find it."""
        if kind != ALERT:
            return
        try:
            self.store.ledger.set_status(key, items.DISPATCH_ERROR, note=why, by=items.GATEWAY)
        except Exception as exc:  # noqa: BLE001 - the log line is all that is left to give
            self.logger.error("item %s: cannot record the failed dispatch: %s", key, exc)

    def _notify(self, route: Worker, entries: list[dict[str, Any]], outcome: Outcome) -> None:
        self._tell(self.notices.worker_failed, route, entries, outcome)

    def _tell(
        self,
        notice: Callable[..., None],
        route: Worker,
        entries: list[dict[str, Any]],
        outcome: Outcome,
    ) -> None:
        channel = self._channel(str(entries[0].get("source") or "") if entries else route.via)
        if channel is None:
            self.logger.error("worker %r: nobody to tell: %s", route.session, outcome.reason)
            return
        notice(channel, route.session, entries, outcome, route.runtime)

    def _tell_unsaved(self) -> None:
        """Say once that the state file cannot be written; again only after it could."""
        if not self.store.problem:
            self._unsaved_told = False
        elif not self._unsaved_told:
            channel = self._channel("")
            if channel is not None:
                self._unsaved_told = self.notices.unsaved(channel, self.store.problem)

    def _channel(self, key: str) -> Channel | None:
        """The channel plugin ``key``, and no other: a notice of one service's message does not
        belong in another's. The first one for an old entry, which names none."""
        channels = self.channels()
        if not key:
            return channels[0] if channels else None
        return next((c for c in channels if c.key == key), None)

    def _label(self, entries: list[dict[str, Any]]) -> str:
        source = str(entries[0].get("source") or "")
        channel = self._channel(source)
        return channel.label if channel else source.capitalize()
