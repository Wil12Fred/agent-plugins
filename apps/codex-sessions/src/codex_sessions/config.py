"""What ``codex-sessions`` can be configured with, and the one object it is read from.

Code asks :func:`current` when it acts, never at import. :func:`use` replaces where the
answer comes from: a CLI puts its options there, a test a fixed :class:`Settings`.
"""

from __future__ import annotations

import math
import shlex
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from opscore import config
from opscore.config import Config, Product, Setting, Value


def seconds(value: Any) -> float:
    found = config.number(value)
    if not math.isfinite(found) or found < 0:
        raise ValueError("expected a number of seconds, 0 or more")
    return found


def period(value: Any) -> float:
    found = seconds(value)
    if not found:
        raise ValueError("expected more than 0 seconds")
    return found


def program(value: Any) -> str:
    found = config.text(value).strip()
    if not found:
        raise ValueError("expected a program name or path")
    return found


def arguments(value: Any) -> tuple[str, ...]:
    """A TOML list, or one string split as a shell would: an argument may hold a comma."""
    found = tuple(shlex.split(value)) if isinstance(value, str) else config.words(value)
    if "--" in found:
        raise ValueError("'--' would turn the arguments after it into the prompt")
    return found


DEFAULT_HOME = "~/.codex"

PRODUCT = Product(
    "codex-sessions",
    (
        Setting("binary", program, "codex", "The codex program.", "CODEX_BIN"),
        Setting("home", config.path, DEFAULT_HOME, "Where Codex keeps its sessions.", "CODEX_HOME"),
        Setting(
            "timeout",
            period,
            900.0,
            "Seconds a `codex exec` may take.",
            "CODEX_SESSIONS_TIMEOUT",
        ),
        Setting(
            "wait",
            period,
            900.0,
            "Seconds to wait for a session open in a terminal to answer.",
            "CODEX_SESSIONS_WAIT",
        ),
        Setting(
            "poll", seconds, 3.0, "Seconds between looks for that answer.", "CODEX_SESSIONS_POLL"
        ),
        Setting(
            "start_window",
            seconds,
            120.0,
            "A client writes its first mark in a session at most this long after it starts.",
            "CODEX_SESSIONS_START_WINDOW",
        ),
        Setting(
            "active_window",
            seconds,
            10.0,
            "A transcript written this recently counts as busy when Codex's log is absent.",
            "CODEX_SESSIONS_ACTIVE_WINDOW",
        ),
        Setting(
            "reply_language",
            config.text,
            "",
            "Language `send` and `new` ask for; empty asks for none.",
            "CODEX_SESSIONS_REPLY_LANGUAGE",
        ),
        Setting(
            "reply_suffix",
            config.text,
            "",
            "Text `send` and `new` add to every instruction.",
            "CODEX_SESSIONS_REPLY_SUFFIX",
        ),
        Setting(
            "exec_args",
            arguments,
            (),
            "Extra arguments for `codex exec`, e.g. a model or a sandbox.",
            "CODEX_SESSIONS_EXEC_ARGS",
        ),
    ),
)


@dataclass(frozen=True)
class Settings:
    """The resolved values, typed. Defaults live in :data:`PRODUCT`, nowhere else."""

    binary: str
    home: Path
    timeout: float
    wait: float
    poll: float
    start_window: float
    active_window: float
    reply_language: str
    reply_suffix: str
    exec_args: tuple[str, ...]

    @property
    def sessions_dir(self) -> Path:
        return self.home / "sessions"

    @property
    def directive(self) -> str:
        """What is appended to an instruction typed at the command line."""
        asked = [f"Reply in {self.reply_language}."] if self.reply_language else []
        parts = [*asked, *([self.reply_suffix] if self.reply_suffix else [])]
        return "".join(f"\n\n{part}" for part in parts)


def resolve(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    """Every value with its source."""
    found = PRODUCT.load(options=options, environ=environ)
    if found.values["home"].source != "default":
        return found
    home = Value(Path(DEFAULT_HOME).expanduser(), "default")
    return replace(found, values={**found.values, "home": home})


def settings(found: Config) -> Settings:
    return Settings(**{s.key: found[s.key] for s in PRODUCT.settings})


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    return settings(resolve(options=options, environ=environ))


_provider: ContextVar[Callable[[], Settings]] = ContextVar("codex_settings", default=load)


def current() -> Settings:
    """The settings in force now."""
    return _provider.get()()


def use(provider: Callable[[], Settings]) -> None:
    """Take settings from ``provider`` in this context instead of reading them each time."""
    _provider.set(provider)
