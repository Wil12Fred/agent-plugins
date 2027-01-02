"""Fakes for each port and the contract every plugin must keep, shipped for plugin tests.

``check_engine``, ``check_worker`` and ``check_channel`` raise ``AssertionError`` naming what a
plugin breaks. They call only what changes nothing: no session is started, no worker launched,
no message sent.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError

from agent_sessions.core import Core, Seams, build
from agent_sessions.ports import (
    CHANNELS,
    ENGINES,
    WORKERS,
    Answer,
    Attachment,
    Message,
    Outcome,
    Record,
    missing,
)


class FakeEngine:
    """An engine that knows the sessions it is given and records what it was asked."""

    def __init__(
        self,
        key: str = "engine",
        *,
        sid: str = "",
        sids: Sequence[str] = (),
        pid: int | None = None,
        rows: list[dict[str, Any]] | None = None,
        wake_word: str = "",
        answer: str | None = "hecho",
        order: int = 10,
        archived: Sequence[str] = (),
    ) -> None:
        self.key, self.label, self.order, self.wake_word = key, key.upper(), order, wake_word
        self.sids = tuple(sids) or ((sid,) if sid else ())
        self.pid, self._rows, self.answer = pid, rows or [], answer
        self.last, self.ok = "última", True
        self.needs: list[dict[str, Any]] = []
        self.sent: list[tuple[str, str, str]] = []
        self.models_used: list[str] = []
        self.started: list[dict[str, Any]] = []
        self.acted: list[str] = []
        self.archived_sids = list(archived)

    def resolve(self, sid: str) -> str | None:
        found = [s for s in self.sids if sid and s.startswith(sid)]
        return found[0] if len(found) == 1 else None

    def find_token(self, text: str) -> str | None:
        for token in text.split():
            cleaned = token.strip("`*_<>()[]:.,…")
            if len(cleaned) >= 8 and self.resolve(cleaned):
                return cleaned
        return None

    def last_response(self, sid: str) -> str:
        return self.last if self.resolve(sid) else ""

    def live_pid(self, sid: str) -> int | None:
        return self.pid

    def dispatch(
        self,
        sid: str,
        instruction: str,
        *,
        wait: int,
        fork: bool = False,
        suffix: str = "",
        model: str = "",
    ) -> str:
        self.sent.append((sid, instruction, suffix))
        self.models_used.append(model)
        return f"{self.key}: {instruction}"

    def rows(
        self, *, project: Path | None, all_projects: bool, limit: int, include_closed: bool
    ) -> list[dict[str, Any]]:
        return list(self._rows)

    def interrupt(self, pid: int) -> tuple[bool, str]:
        self.acted.append(f"interrupt {pid}")
        return True, "ok"

    def close(self, pid: int) -> tuple[bool, str]:
        self.acted.append(f"close {pid}")
        return True, "ok"

    def archive(self, sid: str) -> str:
        return "archivada"

    def archived(self, limit: int) -> list[dict[str, Any]]:
        rows = [{"engine": self.key, "sid": s, "status": "archived"} for s in self.archived_sids]
        return rows[:limit]

    def unarchive(self, sid: str) -> str:
        self.acted.append(f"unarchive {sid}")
        return "desarchivada"

    def rename(self, sid: str, name: str) -> tuple[bool, str]:
        self.acted.append(f"rename {sid} {name}")
        return True, "renombrada"

    def delete(self, sid: str) -> str:
        self.acted.append(f"delete {sid}")
        return "eliminada"

    def start(
        self, prompt: str, cwd: Path, *, model: str = "", terminal: str = "auto", suffix: str = ""
    ) -> tuple[str | None, str, str | None]:
        self.sent.append(("new", prompt, suffix))
        self.started.append({"cwd": cwd, "model": model, "terminal": terminal})
        return (self.sids[0] if self.sids else None), "aquí", self.answer

    def healthy(self) -> bool:
        return self.ok

    def requirements(self) -> list[dict[str, Any]]:
        return list(self.needs)


@dataclass(frozen=True)
class FakeSpec:
    """What a fake worker's route keys become."""

    session: str
    cwd: str
    mode: str = "auto"


class FakeWorker:
    """A runtime whose outcomes a test chooses, recording every call."""

    def __init__(self, key: str = "worker", outcome: Outcome | None = None) -> None:
        self.key = key
        self.outcome = outcome or Outcome("inject")
        self.ensured = Outcome("idle", "already running")
        self.restarted = Outcome("relaunch", steps=("stop", "launch"))
        self.raises: Exception | None = None
        self.prompts: list[tuple[str, str]] = []
        self.calls: list[tuple[str, bool]] = []

    def keys(self) -> frozenset[str]:
        return frozenset({"mode"})

    def parse(self, raw: Mapping[str, Any], where: str) -> tuple[FakeSpec, list[str]]:
        mode = raw.get("mode", "auto")
        if mode not in ("auto", "strict"):
            raise ConfigError(f"{where}: key 'mode' is {mode!r}")
        return FakeSpec(str(raw["session"]), str(raw["cwd"]), mode), []

    def summary(self, spec: FakeSpec) -> dict[str, Any]:
        return {"mode": spec.mode}

    def same(self, one: FakeSpec, other: FakeSpec) -> bool:
        return one == other

    def deliver(self, spec: FakeSpec, record: Record, prompt: str, *, recent: bool) -> Outcome:
        self.calls.append(("deliver", recent))
        if self.raises:
            raise self.raises
        if recent and self.outcome.launched:
            return Outcome("busy", "launched moments ago")
        if self.outcome.delivered:
            self.prompts.append((spec.session, prompt))
        return self.outcome

    def ensure(self, spec: FakeSpec, record: Record, *, recent: bool) -> Outcome:
        self.calls.append(("ensure", recent))
        return self.ensured

    def inspect(self, spec: FakeSpec, record: Record) -> Outcome:
        return self.outcome

    def live(self, spec: FakeSpec, record: Record) -> bool:
        return self.outcome.action in {"inject", "idle", "busy", "conflict"}

    def restart(self, spec: FakeSpec, record: Record, *, wait: float) -> Outcome:
        return self.restarted

    def doctor(self, specs: Sequence[FakeSpec]) -> dict[str, Any]:
        return {"ok": True, "workers": [s.session for s in specs]}

    def owns(self, record: Record, sid: str) -> bool:
        return bool(record) and record.get("sid") == sid


class FakeConversant(FakeWorker):
    """A runtime that answers keyed messages: ``converse`` replies with ``reply(spec, record,
    exchange)`` (default: an object with the text), emitting ``start`` and one ``json.delta``.
    Records every exchange. ``terminals``: it has a ``terminal`` key, as some runtimes do."""

    def __init__(self, key: str = "talker", *, terminals: bool = False) -> None:
        super().__init__(key)
        self.terminals = terminals
        self.exchanges: list[tuple[str, dict[str, Any], Any]] = []
        self.reply: Callable[[Any, Record, Any], Any] = lambda spec, record, exchange: {
            "reply": exchange.text
        }
        self.error: tuple[str, str, bool] | None = None
        self.gate: Callable[[], None] = lambda: None
        """Called mid-turn: a test holds a turn open with it."""
        self.activities: list[dict[str, Any]] = []
        """``activity`` events :meth:`converse` emits after ``start``, before :attr:`gate`."""
        self.listed: list[dict[str, Any]] = []
        """What :meth:`models` answers; it counts each call in :attr:`listings`."""
        self.listings = 0
        self.deleted: list[str] = []
        self.noted: list[tuple[str, str, str, str, str]] = []
        """``(conversation, cwd, model, role, content)`` of what :meth:`note` was given."""
        self.usages: list[dict[str, Any]] = []
        self.sessions = True
        self.keeps = ""
        """Why :meth:`forget` fails; ``""``: it does not."""

    model_key = "mode"
    """A model of a keyed profile is given in the fake's own launch key."""

    def models(self, keys: Mapping[str, Any]) -> list[dict[str, Any]]:
        self.listings += 1
        return [dict(r) for r in self.listed]

    def keys(self) -> frozenset[str]:
        return frozenset({"mode", "terminal"} if self.terminals else {"mode"})

    def parse(self, raw: Mapping[str, Any], where: str) -> tuple[FakeSpec, list[str]]:
        """Any ``mode``: a keyed profile's model is given in it."""
        return FakeSpec(str(raw["session"]), str(raw["cwd"]), str(raw.get("mode", "auto"))), []

    def converse(
        self, spec: FakeSpec, record: Record, exchange: Any, emit: Callable[[str, Any], None]
    ) -> Answer:
        self.exchanges.append((spec.session, dict(record), exchange))
        own = "" if self.key == "talker" else f"{self.key}-"  # two fakes never share an id
        sid = str(record.get("sid") or f"sid-{own}{spec.session}-{len(self.exchanges)}")
        known = [*record.get("transcripts", [])]
        kept = {"sid": sid, "transcripts": known if sid in known else [*known, sid]}
        resumed = bool(record.get("sid"))
        emit("start", {"session_id": sid, "resumed": resumed})
        for activity in self.activities:
            emit("activity", activity)
        self.gate()
        if self.error is not None:
            code, message, retryable = self.error
            return Answer(kept, None, sid, resumed, code, message, retryable)
        output = self.reply(spec, record, exchange)
        emit("json.delta", {"partial": output})
        return Answer(kept, output, sid, resumed, stop_reason="end")

    def session_of(self, spec: FakeSpec, record: Record) -> str | None:
        return str(record.get("sid") or "") or None

    def forget(self, spec: FakeSpec, record: Record) -> None:
        if self.keeps:
            raise OSError(self.keeps)
        self.deleted += record.get("transcripts", [])

    def note(self, ident: str, cwd: Any, model: str, messages: Any, usage: Any = None) -> str:
        if self.keeps:
            raise OSError(self.keeps)
        self.usages.append(dict(usage or {}))
        self.noted += [(ident, str(cwd), model, m["role"], m["content"]) for m in messages]
        return ident

    def switch(self, spec: FakeSpec, record: Record, transcript: str) -> Record | None:
        known = list(record.get("transcripts", []))
        if not transcript:
            return {"transcripts": known}
        return {"sid": transcript, "transcripts": known} if transcript in known else None


@dataclass
class FakeChannel:
    """A conversation service in memory. Tests fill in what reading a thread would find."""

    key: str = "chat"
    label: str = "Chat"
    url: str = "https://chat.example.com"
    contexts: dict[str, Message] = field(default_factory=dict)
    """By thread: the ``parent``, ``thread_hint`` and ``thread_owned`` a read would fill in."""
    past: dict[str, list[Message]] = field(default_factory=dict)
    unreadable: frozenset[str] = frozenset()
    inbox: list[Message] = field(default_factory=list)
    posts: list[dict[str, str]] = field(default_factory=list)
    previews: list[str] = field(default_factory=list)
    edits: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    marked: list[tuple[str, str]] = field(default_factory=list)
    asked: list[tuple[str, float]] = field(default_factory=list)
    reads: int = 0
    fetched: int = 0
    files: dict[str, Attachment] = field(default_factory=dict)
    """By attachment name: what fetching it gives."""
    broken: bool = False

    def post(
        self, channel: str, text: str, *, thread: str = "", session: str = "", preview: str = ""
    ) -> str:
        if self.broken:
            raise OSError("service unreachable")
        self.posts.append({"channel": channel, "text": text, "thread": thread, "session": session})
        self.previews.append(preview)
        return f"p{len(self.posts)}"

    def edit(self, channel: str, message: str, text: str, *, session: str = "") -> None:
        self.edits.append(text)

    def delete(self, channel: str, message: str) -> None:
        self.deleted.append(message)

    def mark_working(self, channel: str, thread: str) -> None:
        self.marked.append((channel, thread))

    def link(self, channel: str, message: str, thread: str = "") -> str:
        if not self.url:
            return ""
        return f"{self.url}/{channel}/{message}" + (
            f"?thread={thread}" if thread not in ("", message) else ""
        )

    def parse_link(self, text: str) -> tuple[str, str] | None:
        head, _, thread = text.strip().strip("<>").partition("?thread=")
        parts = head.removeprefix(f"{self.url}/").split("/")
        if not self.url or not head.startswith(f"{self.url}/") or len(parts) != 2:
            return None
        return parts[0], thread or parts[1]

    def hyperlink(self, url: str, text: str) -> str:
        return f"<{url}|{text}>"

    def mention(self, user: str) -> str:
        return f"<@{user}>"

    def history(self, channel: str, since: float) -> list[Message]:
        self.asked.append((channel, since))
        if channel in self.unreadable:
            raise OSError("not in channel")
        return list(self.past.get(channel, []))

    def context(self, message: Message, *, owner_only: bool = False) -> Message:
        self.reads += 1
        if owner_only:
            owned = self.contexts.get(message.thread)
            return replace(message, thread_owned=bool(owned and owned.thread_owned))
        found = self.contexts.get(message.thread)
        if found is None:
            return replace(message, thread_owned=bool(message.thread_owned))
        return replace(
            message,
            thread_owned=found.thread_owned,
            thread_hint=found.thread_hint,
            parent=found.parent,
        )

    def fetch(self, message: Message) -> Message:
        self.fetched += 1
        got = tuple(self.files.get(a.name, a) for a in message.attachments)
        return replace(message, attachments=got)

    def serve(self, handler: Callable[[Message], None]) -> None:
        for message in self.inbox:
            handler(message)


class Point:
    """An entry point whose plugin is already there (or fails to load)."""

    def __init__(self, name: str, found: Any) -> None:
        self.name, self.found, self.dist = name, found, None

    def load(self) -> Any:
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


def points(
    engines: Iterable[Any] = (), workers: Iterable[Any] = (), channels: Iterable[Any] = ()
) -> Callable[[str], Iterable[EntryPoint]]:
    """Entry points for exactly these plugins, instead of whatever is installed."""
    groups = {ENGINES: list(engines), WORKERS: list(workers), CHANNELS: list(channels)}

    def find(group: str) -> Iterable[Any]:
        return [p if isinstance(p, Point) else Point(p.key, p) for p in groups[group]]

    return find


def inline(work: Callable[[], object], name: str) -> None:
    """A thread starter that runs the work at once, so assertions do not race."""
    work()


def make_core(
    *,
    engines: Iterable[Any] = (),
    workers: Iterable[Any] = (),
    channels: Iterable[Any] = (),
    environ: Mapping[str, str] | None = None,
    options: Mapping[str, Any] | None = None,
    **seams: Any,
) -> Core:
    """The real composition over fakes, with threads inline and no waiting."""
    made = Seams(
        points=points(engines, workers, channels),
        **{"start": inline, "sleep": lambda s: None, **seams},
    )
    return build(options, environ if environ is not None else {}, seams=made)


# --- the contract -------------------------------------------------------------
def _port(group: str, plugin: Any) -> None:
    assert not isinstance(plugin, type), f"{plugin!r}: the entry point must name an instance"
    absent = missing(group, plugin)
    assert not absent, f"{plugin!r} lacks {', '.join(absent)}"
    assert isinstance(plugin.key, str) and plugin.key, "key must be a non-empty text"


UNKNOWN = "ffffffff-0000-4000-8000-00000000dead"


def check_engine(engine: Any) -> None:
    """Rule set for an engine: it knows nothing about an id that does not exist."""
    _port(ENGINES, engine)
    assert isinstance(engine.label, str) and engine.label, "label must be a non-empty text"
    assert isinstance(engine.order, int), "order must be a whole number"
    word = engine.wake_word
    assert word == word.lower().strip() and " " not in word, "wake_word: one lower-case word"
    assert engine.resolve(UNKNOWN) is None, "an unknown id must not resolve"
    assert engine.find_token("una frase sin identificador") is None, "prose names no session"
    assert engine.find_token("") is None, "no text names no session"
    assert engine.last_response(UNKNOWN) == "", "an unknown session has no response"
    assert engine.live_pid(UNKNOWN) is None, "an unknown session is not live"
    for row in engine.requirements():
        absent = {"program", "level", "satisfied", "purpose", "install"} - set(row)
        assert not absent, f"requirement {row!r} lacks {sorted(absent)}"


def check_worker(
    runtime: Any,
    raw: Mapping[str, Any],
    *,
    other: Mapping[str, Any],
    invalid: Mapping[str, Any],
) -> None:
    """Rule set for a worker runtime. ``raw`` and ``other`` are valid route keys (``session``
    and ``cwd`` included) that must not share a worker; ``invalid`` must be refused."""
    _port(WORKERS, runtime)
    assert isinstance(runtime.keys(), frozenset), "keys() must be a frozenset"
    spec, warnings = runtime.parse(dict(raw), "here")
    assert isinstance(warnings, list), "parse returns (spec, warnings)"
    assert runtime.same(spec, runtime.parse(dict(raw), "here")[0]), "equal keys share a worker"
    assert not runtime.same(spec, runtime.parse(dict(other), "here")[0]), "these must not"
    assert isinstance(runtime.summary(spec), dict), "summary must be a dict"
    assert callable(getattr(runtime, "live", None)), "worker runtime must report liveness"
    assert not runtime.owns({}, UNKNOWN), "an empty record owns nothing"
    try:
        runtime.parse(dict(invalid), "HERE")
    except ConfigError as exc:
        assert "HERE" in exc.message, "a refusal must name where"
    else:
        raise AssertionError("an invalid route was accepted")


def check_channel(channel: Any) -> None:
    """Rule set for a channel: its links, mentions and addresses, without sending anything."""
    _port(CHANNELS, channel)
    assert isinstance(channel.label, str) and channel.label, "label must be a non-empty text"
    assert "U0" in channel.mention("U0"), "a mention must carry the user"
    assert "item" in channel.hyperlink("https://example.com/x", "item"), "hyperlink shows its text"
    link = channel.link("C0CHANNEL", "1700000000.000100")
    assert isinstance(link, str), "link is a text, empty when it cannot be built"
    if link:
        assert channel.parse_link(link) == ("C0CHANNEL", "1700000000.000100"), "links round-trip"
        reply = channel.link("C0CHANNEL", "1700000001.000100", "1700000000.000100")
        found = channel.parse_link(reply)
        assert found == ("C0CHANNEL", "1700000000.000100"), "a reply's link names its thread"
    assert channel.parse_link("https://example.com/somewhere/else") is None, "not its link"
