"""The sessions of keyed profiles: none -> live -> dormant -> live, driven by their owners.

Per ``(profile, key)``:

==========  ===================================================================================
none        the key never sent a message: nothing is stored, nothing runs
live        a message arrived; counted against the profile's ``instances``
dormant    its owner was away for ``archive_offline_after``, or sent nothing for
            ``archive_idle_after``, or it was the least recently written live session when
            another key needed its slot; the conversation is kept and the next message resumes it
==========  ===================================================================================

Presence is what the application reports (``online`` true on its heartbeat, false when the
user leaves); the channel never guesses it, it only notices when the heartbeat stops. A live
session in the middle of a turn is never put to sleep or evicted, and one key has one turn at a
time. Time is a seam (``clock``), so the timers are tested without waiting.

No engine is named here: a profile's runtime is whatever its ``engine`` is, and a turn is its
``converse``. Every answer is validated against the profile's ``output_schema`` before it is
sent as ``done``.

**Models.** Each transcript runs on one ``engine:model`` (a profile of one engine has one,
:func:`agent_sessions.catalog.default_model`). A key with no current transcript starts one on
the model its message asks for, else the one ``resume`` chose, else the profile's default; a
message asking for another model than its current transcript's is refused
(``409 model_mismatch``): switching is ``resume {"transcript": null, "model"}``. Resuming an
earlier transcript resumes it on its own model. Each model's engine record is kept apart
(:attr:`Entry.records`), so engines never read each other's.

**What a turn is doing.** While a key answers, ``activity`` events say what it does:
``{"kind": "thinking" | "tool" | "writing", "label", "at"}``. ``thinking`` comes with
``start``, ``writing`` with the first ``json.delta``; a ``tool`` only from an engine that
reports its tools' calls. The label is the profile's ``activity_labels`` for it, else a fixed
English word: a tool's name never leaves the channel. Two alike in a row are sent once. A busy
key's ``409`` says when its turn began and what it last did, and :meth:`Pool.watch` follows a
turn already running: its ``start``, last ``activity`` and last ``json.delta`` again, then
the rest as it happens, up to its ``done`` or ``error``.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from logging import getLogger
from pathlib import Path
from typing import Any

from agent_sessions import catalog
from agent_sessions import keyed as keyed_mod
from agent_sessions.ports import Exchange
from agent_sessions.routes import Profile
from opscore import jsonschema
from opscore.errors import ConfigError

from app_channel.store import DORMANT, LIVE, NONE, Entry, Store

_log = getLogger(__name__)
Emit = Callable[[str, Mapping[str, Any]], None]
History = tuple[Mapping[str, str], ...] | None
OWN_EVENTS = frozenset({"done", "error"})
"""Sent by the channel alone, from the engine's answer."""
LABELS = {"thinking": "Thinking", "writing": "Writing", "*": "Working"}
"""What ``activity`` says when the profile's ``activity_labels`` does not."""


EFFORT = re.compile(r"[a-z]{1,16}")
"""An effort's form (``low``, ``xhigh``…): what it means is the engine's."""


class ChannelError(Exception):
    """Refused before any stream: a contract code, an HTTP status, and whether to retry."""

    def __init__(self, code: str, message: str, status: int, retryable: bool = False) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.retryable = code, message, status, retryable

        self.turn: dict[str, Any] | None = None
        """For ``busy``: the running turn's ``started_at`` and ``last_activity``."""

    def body(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "error": {"code": self.code, "message": self.message, "retryable": self.retryable}
        }
        if self.turn is not None:
            found["turn"] = self.turn
        return found


@dataclass
class _Turn:
    """A turn running: what a busy answer says of it and what :meth:`Pool.watch` replays."""

    started_at: float
    start: Mapping[str, Any] | None = None
    activity: Mapping[str, Any] | None = None
    partial: Mapping[str, Any] | None = None
    watchers: list[Emit] = field(default_factory=list)


@dataclass(frozen=True)
class Ticket:
    """A turn admitted: the key's entry as it was before, and the slot it holds."""

    key: str
    resumed: bool
    model: str = ""
    effort: str = ""
    """How long the model thinks on this turn (the message's, else the key's)."""
    turn: str = ""
    """This turn's own id (given in the stream's ``x-turn`` header): what gives it up, and no
    later turn of the key."""


class Pool:
    """The sessions of one keyed profile."""

    def __init__(
        self, profile: Profile, store: Store, clock: Callable[[], float] = time.time
    ) -> None:
        if profile.keyed is None:
            raise ConfigError(f"profile {profile.name!r} is not keyed")
        self.profile = profile
        self.keyed: keyed_mod.Keyed = profile.keyed
        self.store = store
        self.clock = clock
        self.lock = threading.Lock()
        self.busy: set[str] = set()
        self.turns: dict[str, _Turn] = {}
        """Each busy key's turn, from :meth:`begin` until its ``done`` or ``error``."""
        self.begun: dict[str, str] = {}
        """The conversation each busy key's turn is in, from its ``start`` until it is recorded: a
        first answer takes its time, and whoever lists the sessions sees it already."""
        self.stops: dict[str, tuple[str, threading.Event]] = {}
        """Each busy key's turn id and stop: set by :meth:`cancel`, read by the engine."""

    @property
    def name(self) -> str:
        return self.profile.name

    # --- timers --------------------------------------------------------------------
    def _sweep(self, now: float) -> list[tuple[str, str]]:
        """Put to sleep every live, idle-handed session whose timer ran out. Holds the lock."""
        done: list[tuple[str, str]] = []
        for entry in list(self.store):
            if entry.state != LIVE or entry.key in self.busy:
                continue
            reason = ""
            if now - entry.last_seen_at >= self.keyed.offline_after:
                reason = "offline"
            elif now - entry.last_message_at >= self.keyed.idle_after:
                reason = "idle"
            if reason:
                self.store.put(entry.dormant(reason))
                done.append((entry.key, reason))
                _log.info("%s/%s dormant: %s", self.name, entry.key, reason)
        return done

    def sweep(self) -> list[tuple[str, str]]:
        with self.lock:
            return self._sweep(self.clock())

    # --- presence ------------------------------------------------------------------
    def presence(self, key: str, online: bool) -> str:
        """Record what the application says of ``key``'s owner; the state after it."""
        _session(self.name, key)
        with self.lock:
            now = self.clock()
            entry = self.store.get(key)
            if entry is not None:
                self.store.put(replace(entry, online=online, last_seen_at=now))
            self._sweep(now)
            found = self.store.get(key)
            return found.state if found else NONE

    # --- a turn --------------------------------------------------------------------
    # --- models --------------------------------------------------------------------
    @property
    def default_model(self) -> str:
        return catalog.default_model(self.profile)

    def models(self) -> dict[str, Any]:
        """What the profile offers now (discovered, allowed), and its default."""
        rows, default = catalog.profile_models(self.profile)
        keep = (
            "id",
            "label",
            "engine",
            "category",
            "available",
            "reason",
            "context_window",
            "efforts",
        )
        optional = ("category", "efforts")  # said only when the engine says them
        said = [{k: r.get(k) for k in keep if k not in optional or k in r} for r in rows]
        return {"models": said, "default": default}

    def _offered(self, model: str) -> str:
        """``model``, when the profile allows it and has launch keys for its engine (a glob
        such as ``*:*`` allows models of engines the profile cannot run)."""
        engine = model.partition(":")[0]
        if not catalog.offers(self.profile, model) or engine not in self.profile.engines:
            raise ChannelError(
                "unknown_model",
                f"profile {self.name!r} does not offer model {model!r}; "
                f"GET /v1/apps/{self.name}/models lists those it does",
                404,
            )
        return model

    def _model_of(self, entry: Entry) -> str:
        return entry.model or self.default_model

    def _current_of(self, entry: Entry) -> str:
        """The current transcript: recorded, else what the engine's record holds (an entry
        written before the channel recorded it)."""
        if entry.current or not entry.record:
            return entry.current
        try:
            worker = self._worker(entry.key, self._model_of(entry))
        except ConfigError:
            return ""
        session_of = getattr(worker.runtime, "session_of", None)
        return str(session_of(worker.spec, entry.record) or "") if session_of else ""

    def _worker(self, key: str, model: str) -> Any:
        session = keyed_mod.session(self.name, key)
        if self.keyed.models is None:
            return self.profile.instance(session)
        return self.profile.instance(session, model=model)

    def _retarget(self, entry: Entry, model: str) -> Entry:
        """``entry`` with no current transcript, its next one on ``model``: the record of the
        model it leaves is kept, the one of ``model`` taken back with none current."""
        old = self._model_of(entry)
        if model == old and entry.model:
            return replace(entry, current="")
        records = {**entry.records, old: dict(entry.record)}
        record = dict(records.pop(model, {}))
        if record:
            worker = self._worker(entry.key, model)
            switch = getattr(worker.runtime, "switch", None)
            cleared = switch(worker.spec, record, "") if switch else {}
            record = dict(cleared or {})
        return replace(entry, model=model, current="", record=record, records=records)

    # --- a turn --------------------------------------------------------------------
    def begin(self, key: str, model: str | None = None, effort: str | None = None) -> Ticket:
        """Admit one message of ``key``: live now, a slot freed when needed; refused when the
        key is mid-turn or every live session is, for a model the profile does not offer, or
        for another model than its current transcript's."""
        _session(self.name, key)
        if model is not None:
            self._offered(model)
        if effort and not EFFORT.fullmatch(effort):  # "": the model's own again
            raise ChannelError("invalid_request", f"effort {effort!r} is not one", 400)
        with self.lock:
            now = self.clock()
            self._sweep(now)
            if key in self.busy:
                raise self._busy(key, f"{key!r} is answering a message already")
            entry = self.store.get(key)
            base = entry or Entry(key)
            current = self._model_of(base)
            if entry is not None and self._current_of(entry):
                if model is not None and model != current:
                    raise ChannelError(
                        "model_mismatch",
                        f"{key!r} is in a transcript on {current!r}, not {model!r}; start a new "
                        'one on it with resume {"transcript": null, "model": ...}',
                        409,
                    )
                chosen = current
            else:
                chosen = model or base.model or self.default_model
                if entry is not None and chosen != current:
                    base = self._retarget(base, chosen)
            if entry is None or entry.state != LIVE:
                self._make_room(key)
            resumed = bool(self._current_of(base))
            self.store.put(
                replace(
                    base,
                    state=LIVE,
                    reason="",
                    last_message_at=now,
                    last_seen_at=now,
                    online=True,
                    model=chosen,
                    # A message's effort is the key's from then on (2027-01-01).
                    effort=base.effort if effort is None else effort,
                )
            )
            self.busy.add(key)
            turn = secrets.token_urlsafe(9)
            self.stops[key] = (turn, threading.Event())
            self.turns[key] = _Turn(started_at=now)
            return Ticket(key, resumed, chosen, base.effort if effort is None else effort, turn)

    def cancel(self, key: str, turn: str | None = None) -> bool:
        """Give up ``key``'s turn, wherever it is: not started in the engine yet, it never is;
        running, an engine that can stops it (it ends ``cancelled``). With ``turn``, only that
        turn (one that ended is not another's to give up). False with no such turn."""
        _session(self.name, key)
        with self.lock:
            found = self.stops.get(key) if key in self.busy else None
        if found is None or (turn is not None and found[0] != turn):
            return False
        stop = found[1]
        stop.set()
        _log.info("%s/%s: turn given up", self.name, key)
        return True

    def _busy(self, key: str, message: str) -> ChannelError:
        """The ``409 busy`` for ``key``, with what its turn is doing. Holds the lock."""
        error = ChannelError("busy", message, 409, True)
        turn = self.turns.get(key)
        if turn is not None:
            error.turn = {"started_at": _iso(turn.started_at), "last_activity": turn.activity}
        return error

    def _label(self, data: Mapping[str, Any]) -> dict[str, Any] | None:
        """An engine's ``activity`` as the channel sends it; ``None`` for one it does not know."""
        kind = data.get("kind")
        labels = self.keyed.activity_labels
        if kind in ("thinking", "writing"):
            label = labels.get(kind) or LABELS[kind]
        elif kind == "tool":
            tool = str(data.get("tool") or "")
            label = labels.get(tool) or labels.get(tool.rpartition("__")[2]) or ""
            label = label or labels.get("*") or LABELS["*"]
        else:
            return None
        return {"kind": kind, "label": label, "at": _iso(self.clock())}

    def _tell(self, key: str, name: str, data: Mapping[str, Any], emit: Emit) -> None:
        """Send one event of ``key``'s turn to its caller and its watchers, and keep what
        :meth:`watch` replays; the turn is over at ``done`` or ``error``."""
        with self.lock:
            turn = self.turns.get(key)
            if turn is not None:
                if name == "start":
                    turn.start = data
                elif name == "activity":
                    turn.activity = data
                elif name == "json.delta":
                    turn.partial = data
                watchers = list(turn.watchers)
                if name in OWN_EVENTS:
                    self.turns.pop(key, None)
            else:
                watchers = []
        emit(name, data)
        for watcher in watchers:
            try:
                watcher(name, data)
            except Exception:  # noqa: BLE001 - one watcher gone must not stop the turn
                _log.debug("%s/%s: a watcher failed", self.name, key, exc_info=True)

    def watch(self, key: str, emit: Emit) -> Callable[[], None]:
        """:meth:`following` without the turn's id."""
        return self.following(key, emit)[0]

    def following(self, key: str, emit: Emit) -> tuple[Callable[[], None], str]:
        """Follow ``key``'s running turn: what it sent so far that a newcomer needs (``start``,
        the last ``activity`` and ``json.delta``) at once, then each event as it comes, up to
        ``done`` or ``error``. From the moment the key is busy: a turn not started yet is
        followed from its ``start``. Returns what stops following, and the turn's id, which
        gives up this turn and never the next (``cancel``); ``404 no_turn`` when none runs."""
        _session(self.name, key)
        with self.lock:
            turn = self.turns.get(key)
            if turn is None:
                raise ChannelError("no_turn", f"{key!r} is not answering a message", 404)
            for name, data in (
                ("start", turn.start),
                ("activity", turn.activity),
                ("json.delta", turn.partial),
            ):
                if data is not None:
                    emit(name, data)
            turn.watchers.append(emit)
            held = self.stops.get(key)
            turn_id = held[0] if held is not None else ""

        def stop() -> None:
            with self.lock:
                if emit in turn.watchers:
                    turn.watchers.remove(emit)

        return stop, turn_id

    def _make_room(self, key: str) -> None:
        live = [e for e in self.store if e.state == LIVE and e.key != key]
        if len(live) < self.profile.instances:
            return
        idle = [e for e in live if e.key not in self.busy]
        if not idle:
            raise ChannelError(
                "capacity",
                f"profile {self.name!r} has {len(live)} live session(s) answering, its limit "
                f"(instances = {self.profile.instances})",
                429,
                True,
            )
        victim = min(idle, key=lambda e: (e.last_message_at, e.key))
        self.store.put(victim.dormant("evicted"))
        _log.info("%s/%s dormant: evicted for %s", self.name, victim.key, key)

    def run(
        self, ticket: Ticket, text: str, context: Any, emit: Emit, history: History = None
    ) -> None:
        """The admitted turn: the engine's answer, validated, as ``done`` or ``error``.

        ``start`` is sent exactly once, first, whatever the engine did."""
        started = False
        doing: tuple[str, str] | None = None
        kept = _Kept(self, ticket, text, history)

        def send(name: str, data: Mapping[str, Any]) -> None:
            self._tell(ticket.key, name, data, emit)

        def act(found: Mapping[str, Any]) -> None:
            nonlocal doing
            said = self._label(found)
            if said is not None and (said["kind"], said["label"]) != doing:
                doing = (said["kind"], said["label"])
                send("activity", said)

        def relay(name: str, data: Mapping[str, Any]) -> None:
            nonlocal started
            if name in OWN_EVENTS or (name == "start" and started):
                return
            if name != "start" and not started:
                relay("start", {"session_id": "", "resumed": ticket.resumed})
            if name == "activity":
                act(data)
                return
            if name == "json.delta":
                act({"kind": "writing"})
            if name == "start":
                started = True
                with self.lock:
                    self.begun[ticket.key] = str(data.get("session_id") or "")
                kept.begin(data)
                data = {**data, "key": ticket.key, "profile": self.name}
            send(name, data)
            if name == "start":
                act({"kind": "thinking"})
            if name == "usage":
                kept.usage = data

        record: Mapping[str, Any] | None = None
        session_id = ""
        with self.lock:
            held = self.stops.get(ticket.key)
        stop = held[1] if held is not None else None
        try:
            if stop is not None and stop.is_set():
                # Given up before the engine was asked: it never is.
                relay("start", {"session_id": "", "resumed": ticket.resumed})
                send("error", _error("cancelled", "the turn was given up", False))
                return
            answer = self._converse(ticket, text, context, relay, history, stop)
            record, session_id = answer.record, str(answer.session_id or "")
            if not started:
                relay("start", {"session_id": answer.session_id, "resumed": answer.resumed})
            if answer.error:
                send("error", _error(answer.error, answer.message, answer.retryable))
                return
            if problems := _invalid(answer.output, self.keyed.schema):
                send(
                    "error",
                    _error("schema_mismatch", "the answer failed the schema: " + problems, True),
                )
                return
            kept.end(answer.output)
            send(
                "done",
                {"output": answer.output, "text": answer.text, "stop_reason": answer.stop_reason},
            )
        except Exception as exc:  # noqa: BLE001 - an engine that breaks is an answer, not a hang
            _log.exception("%s/%s: the engine failed", self.name, ticket.key)
            if not started:
                relay("start", {"session_id": "", "resumed": ticket.resumed})
            send("error", _error("upstream", f"the engine failed: {exc}", False))
        finally:
            self._end(ticket, record, session_id)

    def abandon(self, ticket: Ticket) -> None:
        """Give the slot back when the turn will not run after all."""
        self._end(ticket, None)

    def _converse(
        self,
        ticket: Ticket,
        text: str,
        context: Any,
        emit: Emit,
        history: History,
        stop: threading.Event | None = None,
    ) -> Any:
        with self.lock:
            entry = self.store.get(ticket.key)
        worker = self._worker(ticket.key, ticket.model or self.default_model)
        exchange = Exchange(
            key=ticket.key,
            text=text,
            schema=self.keyed.schema,
            schema_file=self.keyed.output_schema,
            context=context,
            history=history,
            effort=ticket.effort,
            stop=stop,
        )
        converse = getattr(worker.runtime, "converse")  # noqa: B009 - optional on the port
        return converse(worker.spec, dict(entry.record) if entry else {}, exchange, emit)

    def _end(self, ticket: Ticket, record: Mapping[str, Any] | None, session_id: str = "") -> None:
        with self.lock:
            self.busy.discard(ticket.key)
            self.begun.pop(ticket.key, None)
            self.stops.pop(ticket.key, None)
            left = self.turns.pop(ticket.key, None)
            self._keep(ticket, record, session_id)
        if left is not None:
            # Still followed, so no done or error reached the followers: close them, never a
            # stream that waits for good.
            gone = _error("upstream", "the turn ended without its last event", True)
            for watcher in left.watchers:
                try:
                    watcher("error", gone)
                except Exception:  # noqa: BLE001 - one watcher gone must not stop the others
                    _log.debug("%s/%s: a watcher failed", self.name, ticket.key, exc_info=True)

    def _keep(self, ticket: Ticket, record: Mapping[str, Any] | None, session_id: str) -> None:
        """Keep what the turn left in the key's entry. Holds the lock."""
        entry = self.store.get(ticket.key)
        if entry is None or record is None:
            return
        if session_id:
            model = ticket.model or self._model_of(entry)
            entry = replace(
                entry,
                current=session_id,
                transcripts={**entry.transcripts, session_id: model},
            )
        self.store.put(replace(entry, record=dict(record)))

    # --- listing and forgetting ----------------------------------------------------
    def rows(self) -> list[dict[str, Any]]:
        with self.lock:
            self._sweep(self.clock())
            return [
                {
                    "key": e.key,
                    "state": e.state,
                    "last_message_at": _iso(e.last_message_at),
                    "last_seen_at": _iso(e.last_seen_at),
                    "online": e.online,
                    "reason": e.reason,
                    "model": self._model_of(e),
                    "session_id": self.begun.get(e.key) or self._current_of(e),
                }
                for e in self.store
            ]

    def resume(self, key: str, transcript: str | None, model: str | None = None) -> dict[str, Any]:
        """Switch ``key``'s session to an earlier conversation of its own (``transcript``, a
        ``session_id`` it had), on that conversation's own model: the next message continues
        it; the previous one stays stored, dormant. Its state is unchanged: a live session
        stays live. ``None``: no current one, the next message starts a new conversation, on
        ``model`` when given (else the profile's default). Refused mid-turn (409), for a key
        that never wrote or a conversation it never had (404), and for a model with an
        earlier transcript (400: it runs on its own)."""
        _session(self.name, key)
        if model is not None:
            if transcript is not None:
                raise ChannelError(
                    "invalid_request",
                    "an earlier transcript resumes on its own model: give model only with "
                    '{"transcript": null}',
                    400,
                )
            self._offered(model)
        with self.lock:
            if key in self.busy:
                raise self._busy(key, f"{key!r} is answering a message")
            entry = self.store.get(key)
            if entry is None:
                raise ChannelError(
                    "unknown_transcript", f"{key!r} has no conversation {transcript!r}", 404
                )
            was = self._model_of(entry)
            previous = self._current_of(entry)
            if transcript is None:
                target = model or self.default_model
                found_entry = self._retarget(self._cleared(entry), target)
            else:
                target = entry.transcripts.get(transcript) or was
                found_entry = self._switched(entry, transcript, was, target)
            self.store.put(found_entry)
            _log.info(
                "%s/%s resumed %s on %s (was %s)", self.name, key, transcript, target, previous
            )
            return {
                "session_id": transcript or None,
                "previous": previous or None,
                "model": target,
            }

    def _cleared(self, entry: Entry) -> Entry:
        """``entry`` with no current transcript on its own model."""
        worker = self._worker(entry.key, self._model_of(entry))
        switch = getattr(worker.runtime, "switch", None)
        if switch is None:
            raise ChannelError(
                "invalid_request",
                f"engine {worker.runtime.key!r} cannot switch conversations",
                400,
            )
        found = switch(worker.spec, dict(entry.record), "")
        return replace(entry, record=dict(found or {}), current="")

    def _switched(self, entry: Entry, transcript: str, was: str, target: str) -> Entry:
        """``entry`` with ``transcript`` (a conversation on ``target``) current."""
        worker = self._worker(entry.key, target)
        switch = getattr(worker.runtime, "switch", None)
        if switch is None:
            raise ChannelError(
                "invalid_request",
                f"engine {worker.runtime.key!r} cannot switch conversations",
                400,
            )
        records = dict(entry.records)
        if target == was:
            record = dict(entry.record)
        else:
            records[was] = dict(entry.record)
            record = dict(records.pop(target, {}))
        found = switch(worker.spec, record, transcript)
        if found is None:
            raise ChannelError(
                "unknown_transcript", f"{entry.key!r} has no conversation {transcript!r}", 404
            )
        return replace(
            entry,
            record=dict(found),
            model=target,
            current=transcript,
            records=records,
            transcripts={**entry.transcripts, transcript: target},
        )

    def forget(self, key: str) -> tuple[bool, list[str]]:
        """Delete every conversation of ``key``, the engines' copies included, and forget it.

        ``(whether there was anything, the conversations an engine cannot delete)``. Refused
        mid-turn. When an engine fails to delete one, nothing is forgotten (502, retryable):
        without its entry nobody could ask for it again.
        """
        _session(self.name, key)
        with self.lock:
            if key in self.busy:
                raise self._busy(key, f"{key!r} is answering a message")
            entry = self.store.get(key)
            if entry is None:
                return self.store.drop(key), []
            self.busy.add(key)  # the engines take their time, and other keys must not wait
        try:
            kept = self._delete(entry)
            with self.lock:
                self.store.drop(key)
            return True, kept
        finally:
            with self.lock:
                self.busy.discard(key)

    def _delete(self, entry: Entry) -> list[str]:
        """Have each engine delete its conversations of ``entry``; those that cannot."""
        current = self._model_of(entry)
        kept: list[str] = []
        for model, record in {**entry.records, current: entry.record}.items():
            if not record:
                continue
            theirs = [t for t, ran in entry.transcripts.items() if ran == model]
            try:
                worker = self._worker(entry.key, model)
            except ConfigError:
                kept += theirs  # an engine or a model that is not here any more
                continue
            if self.keyed.keeper is not None and not getattr(worker.runtime, "sessions", True):
                self._forget_kept(entry.key, theirs)
            delete = getattr(worker.runtime, "forget", None)
            if delete is None:
                kept += theirs
                continue
            try:
                delete(worker.spec, dict(record))
            except Exception as exc:  # noqa: BLE001 - an engine is a plugin: any failure is one
                _log.warning("%s/%s not forgotten on %s: %s", self.name, entry.key, model, exc)
                raise ChannelError(
                    "upstream", f"{entry.key!r} could not be deleted: {exc}", 502, True
                ) from exc
        if kept:
            _log.warning(
                "%s/%s forgotten, but its engine keeps %s", self.name, entry.key, ", ".join(kept)
            )
        return kept

    def _forget_kept(self, key: str, transcripts: list[str]) -> None:
        """Delete the sessions another engine keeps of these conversations."""
        try:
            self.keyed.keeper.forget(None, {"transcripts": transcripts})
        except Exception as exc:  # noqa: BLE001 - an engine is a plugin: any failure is one
            raise ChannelError(
                "upstream", f"{key!r} could not be deleted: {exc}", 502, True
            ) from exc


class _Kept:
    """One turn of an engine with no sessions, kept as a session of ``sessions_in``'s.

    Only for looking: a failure is logged and the answer goes out the same."""

    def __init__(self, pool: Pool, ticket: Ticket, text: str, history: History) -> None:
        self.pool, self.text, self.history = pool, text, history
        self.keyed = pool.keyed
        self.ident, self.model = "", ticket.model
        self.usage: Mapping[str, Any] = {}
        self.wanted = self.keyed.keeper is not None and not getattr(
            pool._worker(ticket.key, ticket.model or pool.default_model).runtime, "sessions", True
        )

    def begin(self, start: Mapping[str, Any]) -> None:
        """The session, with what the learner asked: there as soon as the answer starts."""
        self.ident = str(start.get("session_id") or "")
        self.model = str(start.get("model") or self.model)
        earlier = () if start.get("resumed") else self.history or ()
        self._note([*earlier, {"role": "user", "content": self.text}])

    def end(self, output: Any) -> None:
        said = output.get(self.keyed.answer_field) if isinstance(output, dict) else None
        if not isinstance(said, str) or not said.strip():
            said = json.dumps(output, ensure_ascii=False)
        self._note([{"role": "assistant", "content": said}], self.usage)

    def _note(
        self, messages: list[Mapping[str, str]], usage: Mapping[str, Any] | None = None
    ) -> None:
        if not self.wanted or not self.ident:
            return
        try:
            self.keyed.keeper.note(self.ident, self.keyed.folder, self.model, messages, usage)
        except Exception as exc:  # noqa: BLE001 - a plugin, and only for looking
            _log.warning("%s: %s not kept as a session: %s", self.pool.name, self.ident, exc)


class Channel:
    """Every keyed profile served, by name."""

    def __init__(self, pools: Mapping[str, Pool]) -> None:
        self.pools = dict(pools)

    @classmethod
    def build(
        cls,
        profiles: Mapping[str, Profile],
        state_dir: Path,
        clock: Callable[[], float] = time.time,
        only: tuple[str, ...] = (),
    ) -> Channel:
        """A pool for each keyed profile (``only``: those named, each of which must be one)."""
        keyed = {n: p for n, p in profiles.items() if p.keyed is not None}
        for name in only:
            if name not in keyed:
                raise ConfigError(
                    f"profile {name!r} is not a keyed profile of the routes file",
                    detail=f"keyed profiles: {', '.join(sorted(keyed)) or 'none'}",
                )
        chosen = {n: p for n, p in keyed.items() if not only or n in only}
        return cls({n: Pool(p, Store(state_dir / n), clock) for n, p in chosen.items()})

    def pool(self, name: str) -> Pool:
        found = self.pools.get(name)
        if found is None:
            known = ", ".join(sorted(self.pools)) or "none"
            raise ChannelError("unknown_profile", f"no keyed profile {name!r}; known: {known}", 404)
        return found

    def sweep(self) -> None:
        for pool in self.pools.values():
            pool.sweep()


def _session(profile: str, key: str) -> str:
    try:
        return keyed_mod.session(profile, key)
    except ConfigError as exc:
        raise ChannelError("invalid_request", exc.message, 400) from None


def _invalid(output: Any, schema: Mapping[str, Any]) -> str:
    if not isinstance(output, dict):
        return "the answer is not an object"
    return "; ".join(jsonschema.validate(output, schema)[:5])


def _error(code: str, message: str, retryable: bool) -> dict[str, Any]:
    return {"code": code, "message": message, "retryable": retryable}


def _iso(at: float) -> str | None:
    if not at:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))


__all__ = ["DORMANT", "LIVE", "NONE", "Channel", "ChannelError", "Pool", "Ticket"]
