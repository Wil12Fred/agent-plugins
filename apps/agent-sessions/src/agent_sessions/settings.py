"""Everything the session manager can be configured with, resolved by :mod:`opscore.config`."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from opscore.config import Config, Product, Setting, period, seconds, size, text, words
from opscore.errors import ConfigError

from agent_sessions import legacy
from agent_sessions.ports import CHANNELS, ENGINES, EVERYBODY, WORKERS, Channel, Operated
from agent_sessions.texts import Texts

NOBODY = frozenset({""})
"""An allowlist no author is on."""


def _scope(entry: str) -> tuple[str, str]:
    """``plugin=id`` as ``(plugin, id)``; a bare id is every plugin's."""
    scope, sep, user = entry.partition("=")
    return (scope, user) if sep else ("", entry)


def optional_path(value: Any) -> Path | None:
    raw = text(value).strip()
    return Path(raw).expanduser() if raw else None


def names(value: Any) -> tuple[str, ...]:
    """A TOML list, or a comma-separated string: a name may hold spaces."""
    parts = value.split(",") if isinstance(value, str) else words(value)
    return tuple(p.strip() for p in parts if p.strip())


def lowered(value: Any) -> tuple[str, ...]:
    return tuple(w.casefold() for w in words(value))


def control_channels(value: Any) -> dict[str, str]:
    """``{plugin: channel}``: a TOML table, or ``plugin=channel`` items. A bare channel id is
    for every plugin (key ``""``)."""
    if isinstance(value, Mapping):
        pairs = [(k, text(v)) for k, v in value.items()]
    else:
        items = (w.partition("=") for w in words(value))
        pairs = [(a, b) if sep else ("", a) for a, sep, b in items]
    return {k.strip(): v.strip() for k, v in pairs if v.strip()}


def _s(key: str, parse: Any, default: Any, text_: str, aliases: tuple[str, ...] = ()) -> Setting:
    # GATEWAY_<KEY> is the name from before the package was renamed: it still works and ranks
    # where it did, right below the new name and above every older, one-channel name.
    return Setting(
        key, parse, default, text_, f"AGENT_SESSIONS_{key.upper()}", (legacy.old_env(key), *aliases)
    )


SETTINGS = (
    _s("engines", words, (), "Enabled engine plugins, in order; empty = all installed."),
    _s("workers", words, (), "Enabled worker plugins, in order; empty = all installed."),
    _s("channels", words, (), "Enabled channel plugins, in order; empty = all installed."),
    _s(
        "control_channels",
        control_channels,
        (),
        "Where each channel plugin takes session messages: plugin=id, or one id for all.",
        legacy.CONTROL_CHANNEL,
    ),
    _s(
        "allowed_users",
        words,
        (),
        "Who may drive sessions (id, or plugin=id); empty = everybody in the control channel.",
        legacy.ALLOWED_USERS,
    ),
    _s(
        "projects",
        words,
        (),
        "The projects whose sessions a client sees (client=project, names of the projects index); "
        "a client with none sees every session.",
    ),
    _s(
        "mention_user",
        text,
        "",
        "Who is mentioned in an answer posted in a thread (id, or plugin=id).",
        legacy.MENTION_USER,
    ),
    _s("language", text, "es", "Language of what plugins say, when they have it."),
    _s(
        "reply_directive",
        text,
        "",
        "Appended to every instruction; empty = the reply_directive message.",
    ),
    _s("wait", size, 180, "Seconds to wait for a live session's new answer."),
    _s("new_session_wait", period, 240.0, "Seconds to wait for a new session's first answer."),
    _s("follow_seconds", period, 10.0, "Seconds between reads of a turn being followed."),
    _s("follow_limit", period, 7200.0, "Seconds a turn is followed after the wait."),
    _s("poll_seconds", period, 3.0, "Seconds between reads of a new session's answer."),
    _s("stable_polls", size, 2, "Unchanged reads before a first answer counts as complete."),
    _s(
        "new_session_cwd",
        optional_path,
        None,
        "Where a new session starts; empty = the working directory.",
        legacy.NEW_SESSION_CWD,
    ),
    _s(
        "new_session_terminal",
        text,
        "auto",
        "Which terminal a new session opens in.",
        legacy.NEW_SESSION_TERMINAL,
    ),
    _s("new_session_model", text, "", "Model of a new session; empty = the engine's own."),
    _s("watchdog_seconds", size, 600, "Seconds between health probes.", legacy.WATCHDOG),
    _s(
        "state_file",
        optional_path,
        None,
        "Tracked alerts, worker records and the pending queue.",
        legacy.STATE_FILE,
    ),
    _s("ledger_file", optional_path, None, "The items ledger.", legacy.LEDGER_FILE),
    _s("routes_file", optional_path, None, "The alert routes.", legacy.ROUTES_FILE),
    _s(
        "projects_file",
        optional_path,
        None,
        "The index of projects that declare workers; a routes_file set by name wins over it.",
    ),
    _s(
        "command",
        text,
        "agent-sessions",
        "The command a worker is told to run to record an item.",
        legacy.COMMAND,
    ),
    _s(
        "limits_command",
        words,
        ("plan-limits", "--json", "list"),
        "Command returning plan usage as JSON; unknown or stale usage keeps the default engine.",
    ),
    _s(
        "terminal_statuses",
        names,
        (),
        "Closing statuses beyond done, skipped and taken-by-other.",
        legacy.TERMINAL_STATUSES,
    ),
    _s("default_worker", text, "", "Worker runtime of a route that names none; empty = the first."),
    _s("launch_grace", seconds, 20.0, "Seconds after a launch during which a worker is busy."),
    _s("drain_seconds", period, 15.0, "Seconds between attempts to deliver queued prompts."),
    _s(
        "failure_cooldown",
        seconds,
        300.0,
        "Minimum seconds between two notices of the same failure.",
    ),
    _s("reply_cap", size, 400, "Characters of a thread reply carried into a prompt."),
    _s("question_cap", size, 1500, "Characters of a question carried into a prompt."),
    _s("dedup_max", size, 2000, "Messages remembered to recognise a redelivery."),
    _s(
        "commands",
        lowered,
        ("sessions", "process", "new"),
        "Slash commands a channel handles itself: never routed as messages.",
    ),
    _s(
        "stop_words",
        lowered,
        ("stop", "cancel", "detener", "parar", "cancelar"),
        "Words that interrupt a session.",
    ),
    _s(
        "close_words",
        lowered,
        ("close", "cerrar", "kill", "terminar", "quit", "exit"),
        "Words that end a session's process.",
    ),
    _s("compact_words", lowered, ("compact", "compactar"), "Words that compact a session."),
    _s("clear_words", lowered, ("clear", "limpiar"), "Words that clear a session."),
    _s("compact_command", text, "/compact", "What a compact word becomes."),
    _s("clear_command", text, "/clear", "What a clear word becomes."),
)

KNOWN_KEYS = frozenset({s.key for s in SETTINGS} | {"messages"})
"""What only this package's file holds: how an old file is told from another program's."""

PRODUCT = Product("agent-sessions", SETTINGS, tables=frozenset({"messages"}))


@dataclass(frozen=True)
class Settings:
    """The resolved configuration, its sentences and the environment it came from."""

    config: Config
    texts: Texts
    environ: Mapping[str, str] = field(repr=False)
    operated: Mapping[str, Operated] = field(default_factory=dict)
    """What channels say for themselves, by key: it wins over the settings of the same name."""

    def with_channels(self, channels: Iterable[Channel]) -> Settings:
        """These settings, with what each channel says about who uses it and where."""
        said = {c.key: getattr(c, "operated", None) for c in channels}
        return replace(self, operated={k: v for k, v in said.items() if v is not None})

    def __getitem__(self, key: str) -> Any:
        return self.config[key]

    @property
    def warnings(self) -> tuple[str, ...]:
        return (*self.config.warnings, *self.texts.warnings)

    @property
    def enabled(self) -> dict[str, tuple[str, ...]]:
        return {ENGINES: self["engines"], WORKERS: self["workers"], CHANNELS: self["channels"]}

    def allowed(self, plugin: str) -> frozenset[str]:
        """Who may drive sessions through a channel plugin; empty = everybody there.

        An entry is an id, or ``plugin=id`` for that plugin only. A list that names nobody of
        this plugin lets nobody in: it was written to close, not to open.
        """
        if own := self.operated.get(plugin):
            return frozenset() if EVERYBODY in own.allowed_users else own.allowed_users or NOBODY
        entries = [_scope(u) for u in self["allowed_users"]]
        mine = frozenset(user for scope, user in entries if scope in ("", plugin))
        return mine if mine or not entries else NOBODY

    def projects(self, client: str) -> tuple[str, ...]:
        """The projects ``client`` was given; a bare name is for every client."""
        entries = [_scope(p) for p in self["projects"]]
        return tuple(dict.fromkeys(name for who, name in entries if who in ("", client)))

    def mention_user(self, plugin: str) -> str:
        if own := self.operated.get(plugin):
            return own.mention_user
        scope, user = _scope(self["mention_user"])
        return user if scope in ("", plugin) else ""

    @property
    def state_file(self) -> Path:
        return self["state_file"] or legacy.state_path(self.environ)

    @property
    def ledger_file(self) -> Path:
        return self["ledger_file"] or legacy.ledger_path(self.environ)

    @property
    def routes_file(self) -> Path:
        return self["routes_file"] or legacy.routes_path(self.environ)

    @property
    def routes_origin(self) -> str:
        """Who asked for that routes file, ``""`` when nobody did (the default location)."""
        if self["routes_file"] is None:
            return ""
        source = self.config.values["routes_file"].source
        return source.removeprefix("env ")

    @property
    def projects_file(self) -> Path:
        return self["projects_file"] or legacy.projects_path(self.environ)

    @property
    def projects_origin(self) -> str:
        """Who asked for that projects file, ``""`` when nobody did (the default location)."""
        if self["projects_file"] is None:
            return ""
        return self.config.values["projects_file"].source.removeprefix("env ")

    @property
    def new_session_cwd(self) -> Path:
        return self["new_session_cwd"] or Path.cwd()

    def control_channel(self, plugin: str) -> str:
        if own := self.operated.get(plugin):
            return own.control_channel
        found = dict(self["control_channels"])
        return str(found.get(plugin) or found.get("") or "")

    def reply_directive(self, audience: str) -> str:
        return self["reply_directive"] or self.texts("reply_directive", channel=audience)

    def show(self) -> list[dict[str, Any]]:
        """``config show``: the resolved values, with where the files really are."""
        resolved = {
            "state_file": self.state_file,
            "ledger_file": self.ledger_file,
            "routes_file": self.routes_file,
            "projects_file": self.projects_file,
            "new_session_cwd": self.new_session_cwd,
        }
        rows = self.config.show()
        for row in rows:
            if row["key"] in resolved:
                row["value"] = str(resolved[row["key"]])
        return rows


def load(
    options: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    defaults: Mapping[str, Any] | None = None,
) -> Settings:
    env = os.environ if environ is None else environ
    legacy.refuse_old_config(env, PRODUCT.file(env), PRODUCT.file_variable, KNOWN_KEYS)
    data, target = PRODUCT.read(env)
    messages = data.get("messages", {})
    where = f"{target}: messages"
    if not isinstance(messages, dict):
        raise ConfigError(f"{where}: expected a table")
    config = PRODUCT.load(options=options, environ=env, defaults=defaults)
    values = dict(config.values)
    for key in legacy.SCOPED:
        found = values[key]
        # It came from one of the old one-channel names; GATEWAY_<KEY> was never one channel's.
        if found.deprecated and found.source != f"env {legacy.old_env(key)}":
            values[key] = replace(found, value=legacy.scoped(found.value))
    config = replace(config, values=values)
    return Settings(config, Texts(messages, where, config["language"]), env)
