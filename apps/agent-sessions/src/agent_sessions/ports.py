"""What the session manager needs from an engine, a worker runtime and a channel.

A plugin satisfies its port **structurally**: it imports nothing from here. The frozen
dataclasses are read by attribute for the same reason, so a plugin may return its own class
with the same fields.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

ENGINES = "agent_sessions.engines"
WORKERS = "agent_sessions.workers"
CHANNELS = "agent_sessions.channels"

Record = Mapping[str, Any]
"""What a worker runtime remembers about one worker: opaque here, persisted by name."""

PERSON, SELF, TOOL, SYSTEM = "person", "self", "tool", "system"
"""``Message.kind``: somebody typing; this channel's own identity; a post made through the
service's API under somebody's name; everything else (edits, joins, bots)."""


class Engine(Protocol):
    """An agent you can talk to.

    Optional, read when present:

    * ``lookup_error(sid) -> str``: why ``sid`` names no session when it is not simply unknown
      (it fits several); ``""`` otherwise;
    * ``models: tuple[str, ...]``: model names offered where one can be chosen;
    * ``headless: bool``: ``start(terminal="headless")`` answers once and opens nothing;
    * ``remote_status(names) -> {"sessions": rows, "ok": bool}``: which named sessions
      (``None``: every live one) are reachable from elsewhere;
    * ``turn(sid, turn="") -> Turn | None``: how its newest turn, or the one named, is going; with
      it, an answer that takes longer than the wait is followed until it comes;
    * ``status_label(row) -> str``: what a listing says of a row, when not its ``status``.

    Any plugin may have ``texts: {language: {code: template}}``: the translations of the coded
    sentences (:class:`opscore.said.Said`) it answers with.
    """

    key: str
    label: str
    order: int
    """Lower is asked first; the lowest without a wake word opens new conversations."""
    wake_word: str
    """First word of a message that asks for this engine; ``""`` when none does."""

    def resolve(self, sid: str) -> str | None:
        """The full id of the one session ``sid`` names; ``None`` when none, or several."""
        ...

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

    # Optional: ``history(sid) -> [{role, content, at}]``: what was said, ``user`` and
    # ``assistant``, oldest first. Rows may say ``context_tokens`` and ``context_window``: what
    # the model holds after the last answer, and the most it can; ``None``: not known.
    # Optional: ``activity(sid) -> {running, since, steps}``: the newest turn, each step
    # ``{kind: "tool" | "text", name?, text, state: "running" | "done" | "failed" | "stopped",
    # at}``, oldest first. Asked every second while somebody watches: it must be cheap.
    # It may add ``held``: ``{model?, effort?, tokens, window}``, what the model holds by now.
    # Optional: ``inside(sid) -> [{id, kind: "agent" | "command", name, about, state, at}]``: the
    # subagents it runs and the commands it left in the background, newest first; ``look(sid,
    # id)``: one of them, with ``steps`` (as ``activity``) or ``output``; ``None``: no such thing.
    # Optional: ``stop(sid) -> (done, words)``: end what it is doing and leave the session;
    # ``None``: it does not run. Without it, ``interrupt`` is asked of the process in a terminal.
    # Rows may say ``parent``, the session whose subagent one is, and ``opening``, the first words
    # said in it: those of a session that an agent opened say which one did.
    # Optional: ``folder(sid) -> str``: where it works, as ``rows`` says it (``project``); ``""``:
    # unknown. Asked before anything a client with projects of its own does; without it, the
    # rows are read each time.
    # Optional: ``rename(sid, name) -> (done, words)``: its name in the engine's own program too.
    # Optional: ``chooses_model``, true when ``dispatch`` takes ``model=``: the one a closed
    # session goes on with.
    # Such a ``dispatch``, and ``start``, take ``effort=`` too, one of those ``models_in`` gives.
    # Optional: ``switch_open(sid, model, effort) -> (done, words)``: the same for an open one.
    # Optional: ``answer_form(sid, form, answers) -> (answered, half, words)``: answer the form an
    # open session shows, which ``activity`` gives as ``needs.form``.
    # Optional: ``answer_permission(sid, call, allow) -> (done, words)``: allow, this once, or
    # refuse the call an open session asks permission for, which ``activity`` and listings give as
    # ``needs.permission: {id, tool, text}``.
    # Optional: ``change_mode(sid, mode) -> (changed, mode, words)``: the permission mode of an
    # open session, which ``activity`` gives as ``mode: {now, offered, why?}`` (``why``: nothing
    # is offered, in words); ``mode`` as read back.
    # Optional: ``models_in(cwd) -> {default, default_effort?, models: [{id, label,
    # efforts?}]}``: what a session there can run on, and what it gets when nobody chooses
    # (``""``: its program does not say).
    # Optional: ``skills(cwd) -> [{name, description, call}]``: what a person can call by name
    # in a session there; ``call`` is what is typed.
    # Optional: ``trusted() -> paths``: the folders its own program was told to trust.
    # Optional, to be heard as it changes (``sessions events``): ``watch_paths() ->
    # [(path, depth)]``, the folders whose files are its sessions' truth, with how many levels of
    # folders under each are heard too; ``changes(path,
    # kind) -> [(sid, change)]`` for a file there that was ``created``, ``modified`` or
    # ``deleted``, ``change`` one of ``message`` (a person or the agent said something; its own
    # bookkeeping is not one), ``status``, ``opened``, ``closed``, ``changed`` or ``resync``;
    # ``live_pids() -> {sid: pid}`` of the open ones, whose ends are heard from the kernel; and
    # ``row(sid) -> row | None``, the row of one session as ``rows`` gives it, more cheaply.
    # Optional: ``open(sid, terminal) -> (sid | None, where)``: the session in a terminal
    # (``""``: the one the engine prefers).
    # Optional: ``archived(limit) -> rows``: the archived sessions, newest first, as ``rows``
    # gives them with ``status="archived"``; ``unarchive(sid) -> str``: one of them back in the
    # listings (``sid`` whole, as ``archived`` gave it); ``delete(sid) -> str``: a closed or an
    # archived session, for good. Each answers in words, a refusal included.

    def healthy(self) -> bool: ...
    def requirements(self) -> list[dict[str, Any]]:
        """Rows of ``program``, ``level``, ``satisfied``, ``purpose``, ``install``."""
        ...


@dataclass(frozen=True)
class Turn:
    """One turn of a session: what it last said while it runs, its answer when it ended."""

    id: str
    running: bool
    text: str = ""
    at: str = ""
    """When it said that (ISO 8601)."""


@dataclass(frozen=True)
class Outcome:
    """What a worker runtime did, or would do, with one worker."""

    action: str
    """``inject | launch | relaunch | wake | new | busy | conflict | error | idle``."""
    reason: str = ""
    record: Record | None = None
    """Store this for the worker when it is not ``None``."""
    launched: bool = False
    """Start the "recently launched" grace."""
    warnings: tuple[str, ...] = ()
    advice: str = ""
    """What the operator should do about an error or a conflict."""
    steps: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.action not in ("conflict", "error")

    @property
    def delivered(self) -> bool:
        return self.ok and self.action not in ("busy", "idle")


class WorkerRuntime(Protocol):
    """A named session kept alive to receive work.

    Optional, read when present:

    * ``forward_hint: str``: the tool a worker uses to pass a message to one of its own
      sub-agents; the prompt names it;
    * ``restartable(spec) -> bool``: whether :meth:`restart` applies to it (absent: it does);
    * ``restarts_fresh: bool``: :meth:`restart` takes ``fresh=True``, an empty conversation;
    * ``session_of(spec, record) -> str | None``: the session the record holds for it;
    * ``converse(spec, record, exchange, emit) -> Answer``: one message of a keyed session
      (:mod:`agent_sessions.keyed`), answered with an object for the exchange's schema. It
      calls ``emit(name, data)`` with ``start`` ``{session_id, resumed}`` once, as soon as the
      session is known, then any ``json.delta`` ``{partial}``, ``text.delta`` ``{text}``,
      ``activity`` (``{"kind": "thinking"}``, ``{"kind": "tool", "tool": <name>}``,
      ``{"kind": "writing"}``: what the model moved on to; optional) or ``usage``; never
      ``done`` or ``error``, which the caller sends from the :class:`Answer` once it has
      validated it. ``record`` is ``{}`` for a key's first message;
    * ``switch(spec, record, transcript) -> Record | None``: make an earlier
      conversation of the same key (its id, a ``start.session_id`` it had) current again, the
      previous one kept; ``None`` when the key never had that conversation; ``""``: none
      current, so the next message starts a new one;
    * ``forget(spec, record) -> None``: delete for good every conversation the key had, wherever
      the engine keeps them; raises when one could not be. Absent: the engine's own copies stay,
      and the caller says so;
    * ``sessions: bool = False``: it keeps no session of its own (absent: it does);
    * ``note(ident, cwd, model, messages, usage) -> str``: keep a conversation another engine
      holds as a session of this one, adding ``{role, content}`` messages, and say its id.
      ``ident`` is the conversation's; ``usage``, what the turn's ``usage`` event said
      (``context_tokens``, ``context_window``…) or ``None``. :meth:`forget` with
      ``{"transcripts": [ident]}`` deletes it;
    * ``models(keys) -> [{id, label, available, reason, category?}]``: the models it can be given
      now; ``category`` is the group a person picks it from, in the engine's own words, left
      out when the engine cannot say
      (discovered: what the installed client or the service says), each with whether it can
      answer and why not; ``keys`` are a profile's launch keys for it, ``{}`` when none is in
      question (:mod:`agent_sessions.catalog` keeps the answer a minute);
    * ``model_key: str``: the launch key a model of ``models`` is given in (``model``…);
      without it a keyed profile cannot offer it several models;
    * ``texts``, as for :class:`Engine`.
    """

    key: str

    def parse(self, raw: Mapping[str, Any], where: str) -> tuple[Any, list[str]]:
        """A route's worker keys as an opaque immutable spec, and warnings; raises ConfigError.

        ``raw`` holds the route's keys that are in :meth:`keys`, plus ``session`` and ``cwd``.
        """
        ...

    def keys(self) -> frozenset[str]: ...
    def summary(self, spec: Any) -> dict[str, Any]: ...
    def same(self, one: Any, other: Any) -> bool: ...
    def deliver(self, spec: Any, record: Record, prompt: str, *, recent: bool) -> Outcome: ...
    def ensure(self, spec: Any, record: Record, *, recent: bool) -> Outcome: ...
    def inspect(self, spec: Any, record: Record) -> Outcome: ...
    def restart(self, spec: Any, record: Record, *, wait: float) -> Outcome: ...
    def doctor(self, specs: Sequence[Any]) -> dict[str, Any]: ...
    def owns(self, record: Record, sid: str) -> bool: ...


@dataclass(frozen=True)
class Exchange:
    """One message to a keyed session, as :meth:`WorkerRuntime.converse` is given it."""

    key: str
    """The channel's key: whose session it is."""
    text: str
    schema: Mapping[str, Any]
    """The JSON Schema (draft-07) the answer must be an object of."""
    schema_file: Path
    """The same schema, as the file the profile names."""
    context: Any = None
    """What the application adds to this message alone (any JSON value); ``None``: nothing."""
    history: tuple[Mapping[str, str], ...] | None = None
    """What was said before, as the application keeps it: ``{role, content}``, ``user`` and
    ``assistant`` in turn. ``None``: it did not say. An engine that remembers by itself needs it
    only when it starts a conversation that is not new; one that does not, every time."""
    effort: str = ""
    """How long the model is told to think on this turn (one of the model's ``efforts``, such as
    ``low`` or ``high``); ``""``: its own default. An engine that cannot be told ignores it."""
    stop: threading.Event | None = None
    """Set when the application gives the turn up: an engine that can stops it where it is (not
    started yet: never started) and answers ``cancelled``; one that cannot ends it as usual."""


@dataclass(frozen=True)
class Answer:
    """What :meth:`WorkerRuntime.converse` answers: the object, or why there is none."""

    record: Record | None = None
    """Store this for the key when it is not ``None``."""
    output: Any = None
    session_id: str = ""
    resumed: bool = False
    error: str = ""
    """``""``, or a code of the model gateway contract's table (``schema_mismatch``,
    ``refusal``, ``unreachable``, ``upstream``…)."""
    message: str = ""
    retryable: bool = False
    text: str = ""
    """The answer as text, when there is one besides the object."""
    stop_reason: str = ""


@dataclass(frozen=True)
class Attachment:
    """A file a person attached; ``path`` is set once fetched, ``problem`` when it cannot be."""

    name: str
    path: Path | None = None
    problem: str = ""


@dataclass(frozen=True)
class Message:
    """One message, as a channel hands it over. Differences between channels are data here."""

    channel: str
    id: str
    thread: str
    """The id of its thread's first message; its own id (or ``""``) at top level."""
    author: str
    text: str
    kind: str = PERSON
    trusted: bool = False
    """The channel itself vouches that the author may drive sessions."""
    thread_hint: str = ""
    """Text of our own posts in that thread, and of nobody else's."""
    thread_owned: bool | None = False
    """We started that thread. ``None``: not known yet, :meth:`Channel.context` finds out."""
    email: bool = False
    """``text`` was read from a forwarded email's file because the message had none."""
    reply_count: int = 0
    attachments: tuple[Attachment, ...] = ()
    plain: bool = True
    """False when the service marked it (a shared file, a reply repeated in the channel)."""
    parent: Message | None = None
    """The thread's first message, once :meth:`Channel.context` has read it."""
    direct: bool = False
    """Written to us alone, in the private conversation a service keeps between us and a person."""
    at: float = 0.0
    """When it was written (epoch seconds); 0 when ``id`` itself is that number."""

    @property
    def is_reply(self) -> bool:
        return self.thread not in ("", self.id)

    @property
    def when(self) -> float:
        if self.at:
            return self.at
        try:
            return float(self.id)
        except ValueError:
            return 0.0


EVERYBODY = "*"
"""In a list of who may drive sessions: anyone who can write there."""


@dataclass(frozen=True)
class Operated:
    """Who uses a channel and where, when the channel's own configuration says it."""

    control_channel: str
    allowed_users: frozenset[str]
    """Empty is **nobody**; everybody is :data:`EVERYBODY`, written."""
    mention_user: str = ""


class Channel(Protocol):
    """A conversation service.

    Optional:

    * ``bind(core)``, called once when a :class:`agent_sessions.core.Core` is built, for a
      channel with a surface of its own (buttons, commands) that calls ``core.sessions``;
    * ``several() -> Sequence[Channel]``, for a plugin that stands for more than one: each with
      its own ``key``, ``<plugin>:<name>``, which is what a route's ``via`` says;
    * ``operated``, an :class:`Operated`: it replaces the settings ``control_channels``,
      ``allowed_users`` and ``mention_user`` for that channel;
    * ``takes_messages``, false for one whose messages do not come here.
    """

    key: str
    label: str
    """How people call it, for messages and prompts."""

    def post(
        self, channel: str, text: str, *, thread: str = "", session: str = "", preview: str = ""
    ) -> str:
        """The new message's id. ``preview`` is what a notification of it should show, when
        that is not the beginning of ``text``."""
        ...

    def edit(self, channel: str, message: str, text: str, *, session: str = "") -> None: ...
    def delete(self, channel: str, message: str) -> None: ...
    def mark_working(self, channel: str, thread: str) -> None: ...
    def link(self, channel: str, message: str, thread: str = "") -> str:
        """A URL to the message, ``""`` when it cannot build one."""
        ...

    def parse_link(self, text: str) -> tuple[str, str] | None:
        """``(channel, thread's first message)`` when ``text`` is one of its own links."""
        ...

    def hyperlink(self, url: str, text: str) -> str:
        """``text`` linked to ``url``, in the service's own markup."""
        ...

    def mention(self, user: str) -> str: ...
    def history(self, channel: str, since: float) -> list[Message]: ...
    def context(self, message: Message, *, owner_only: bool = False) -> Message:
        """The message with ``thread_owned``, ``thread_hint`` and ``parent`` filled in;
        ``owner_only`` asks for the first alone, which is cheaper to find out."""
        ...

    def fetch(self, message: Message) -> Message:
        """The message with its attachments on disk (or the problem of each)."""
        ...

    def serve(self, handler: Callable[[Message], None]) -> None: ...


PORTS: Mapping[str, type] = {ENGINES: Engine, WORKERS: WorkerRuntime, CHANNELS: Channel}


def missing(group: str, plugin: Any) -> list[str]:
    """The members of ``group``'s port that ``plugin`` does not have."""
    port = PORTS[group]
    wanted = {n for n in vars(port) if not n.startswith("_")} | set(port.__annotations__)
    return sorted(n for n in wanted if not hasattr(plugin, n))
