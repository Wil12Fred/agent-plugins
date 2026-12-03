"""Everything the gateway can be configured with, resolved by :mod:`opscore.config`."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.config import Config, Product, Setting, integer, number, text, words
from opscore.errors import ConfigError

from gateway import legacy
from gateway.ports import CHANNELS, ENGINES, WORKERS
from gateway.texts import Texts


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


def positive(value: Any) -> float:
    found = number(value)
    if found <= 0:
        raise ValueError("expected a number above 0")
    return found


def whole(value: Any) -> int:
    found = integer(value)
    if found <= 0:
        raise ValueError("expected a whole number above 0")
    return found


def _s(key: str, parse: Any, default: Any, text_: str, aliases: tuple[str, ...] = ()) -> Setting:
    return Setting(key, parse, default, text_, f"GATEWAY_{key.upper()}", aliases)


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
        "Who may drive sessions; empty = everybody in the control channel.",
        legacy.ALLOWED_USERS,
    ),
    _s(
        "mention_user",
        text,
        "",
        "Who is mentioned in an answer posted in a thread.",
        legacy.MENTION_USER,
    ),
    _s(
        "reply_directive",
        text,
        "",
        "Appended to every instruction; empty = the reply_directive message.",
    ),
    _s("wait", whole, 180, "Seconds to wait for a live session's new answer."),
    _s("new_session_wait", positive, 240.0, "Seconds to wait for a new session's first answer."),
    _s("poll_seconds", positive, 3.0, "Seconds between reads of a new session's answer."),
    _s("stable_polls", whole, 2, "Unchanged reads before a first answer counts as complete."),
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
    _s("watchdog_seconds", whole, 600, "Seconds between health probes.", legacy.WATCHDOG),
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
        "command",
        text,
        "gateway",
        "The command a worker is told to run to record an item.",
        legacy.COMMAND,
    ),
    _s(
        "terminal_statuses",
        names,
        (),
        "Closing statuses beyond done, skipped and taken-by-other.",
        legacy.TERMINAL_STATUSES,
    ),
    _s("launch_grace", number, 20.0, "Seconds after a launch during which a worker is busy."),
    _s("drain_seconds", positive, 15.0, "Seconds between attempts to deliver queued prompts."),
    _s(
        "failure_cooldown",
        number,
        300.0,
        "Minimum seconds between two notices of the same failure.",
    ),
    _s("reply_cap", whole, 400, "Characters of a thread reply carried into a prompt."),
    _s("question_cap", whole, 1500, "Characters of a question carried into a prompt."),
    _s("dedup_max", whole, 2000, "Messages remembered to recognise a redelivery."),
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

PRODUCT = Product("gateway", SETTINGS, tables=frozenset({"messages"}))


@dataclass(frozen=True)
class Settings:
    """The resolved configuration, its sentences and the environment it came from."""

    config: Config
    texts: Texts
    environ: Mapping[str, str]

    def __getitem__(self, key: str) -> Any:
        return self.config[key]

    @property
    def warnings(self) -> tuple[str, ...]:
        return (*self.config.warnings, *self.texts.warnings)

    @property
    def enabled(self) -> dict[str, tuple[str, ...]]:
        return {ENGINES: self["engines"], WORKERS: self["workers"], CHANNELS: self["channels"]}

    @property
    def allowed(self) -> frozenset[str]:
        return frozenset(self["allowed_users"])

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
    def new_session_cwd(self) -> Path:
        return self["new_session_cwd"] or Path.cwd()

    def control_channel(self, plugin: str) -> str:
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
            "new_session_cwd": self.new_session_cwd,
        }
        rows = self.config.show()
        for row in rows:
            if row["key"] in resolved:
                row["value"] = str(resolved[row["key"]])
        return rows


def load(
    options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    env = os.environ if environ is None else environ
    data, target = PRODUCT.read(env)
    messages = data.get("messages", {})
    where = f"{target}: messages"
    if not isinstance(messages, dict):
        raise ConfigError(f"{where}: expected a table")
    config = PRODUCT.load(options=options, environ=env)
    return Settings(config, Texts(messages, where), env)
