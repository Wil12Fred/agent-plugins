"""What arrived while nobody was listening, looked for on start.

A **live** delivery of an item already in the ledger is never dispatched again: that is what a
redelivery looks like. The catch-up is different: it re-sends every item of its window whose
thread is still empty and whose ledger entry nobody but the session manager has touched
(:func:`agent_sessions.items.untouched`). "In the ledger" is not "handled": a worker stopped
after the hand-over leaves an item dispatched, unanswered and untouched, and it must be sent again.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from logging import Logger

from agent_sessions import items
from agent_sessions.alerts import ALERT, AlertEvent, Limits, classify
from agent_sessions.ports import Channel, Message
from agent_sessions.queue import AlertStore
from agent_sessions.routes import Route, Routes

Dispatch = Callable[[AlertEvent, Channel], object]


@dataclass
class CatchUp:
    """One pass over every route's channels."""

    routes: Routes
    store: AlertStore
    limits: Limits
    dispatch: Dispatch
    clock: Callable[[], float]
    logger: Logger

    def run(self, channel: Channel) -> list[AlertEvent]:
        """Dispatch, oldest first, the alerts still waiting for someone; returns them."""
        routed: list[AlertEvent] = []
        for route in self.routes.routes:
            if route.backfill_hours <= 0 or route.via not in ("", channel.key):
                continue
            since = self.clock() - route.backfill_hours * 3600
            for where in sorted(route.all_channels):
                routed += self._channel(channel, route, where, since)
        if routed:
            self.logger.info("alert backfill: routed %d pending message(s)", len(routed))
        return routed

    def _channel(
        self, channel: Channel, route: Route, where: str, since: float
    ) -> list[AlertEvent]:
        try:
            messages = channel.history(where, since)
        except Exception as exc:  # noqa: BLE001 - one channel must not stop the others
            self.logger.error("alert backfill: cannot read %s: %s", where, exc)
            return []
        routed = []
        for message in sorted(messages, key=lambda m: m.when):
            event = self._pending(message, channel, route)
            if event is not None:
                routed.append(event)
                self.dispatch(event, channel)
        return routed

    def _pending(self, message: Message, channel: Channel, route: Route) -> AlertEvent | None:
        if message.is_reply or message.reply_count > 0:
            return None
        event = classify(message, channel, route, self.store, self.limits)
        if event is None or event.kind != ALERT:
            return None
        if not event.known:
            return event
        if any(
            e.get("key") == event.key and e.get("kind") == ALERT
            for e in self.store.pending(route.session)
        ):
            self.logger.info("item %s: still queued: not re-sent (catch-up)", event.key)
            return None
        entry = self.store.ledger.get(event.key)
        if not items.untouched(entry):
            self.logger.info(
                "item %s: status %r set by the worker: not re-sent (catch-up)",
                event.key,
                (entry or {}).get("status"),
            )
            return None
        try:
            self.store.ledger.set_status(
                event.key,
                items.DISPATCHED,
                note="re-sent by the catch-up: thread still empty, status untouched",
                by=items.GATEWAY,
            )
        except OSError as exc:  # it is still unanswered, recorded or not
            self.logger.error("item %s: cannot record the catch-up: %s", event.key, exc)
        self.logger.info("item %s: untouched and unanswered: re-sent (catch-up)", event.key)
        return event
