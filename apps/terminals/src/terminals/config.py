"""What ``terminals`` can be configured with, and the one object everything reads it from.

Code asks :func:`current` when it acts, never at import, so an environment variable set or a
file edited afterwards takes effect. :func:`use` replaces where the answer comes from: a CLI
puts its options there, a test a fixed :class:`Settings`.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, replace
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import Any

from opscore import config
from opscore.config import Config, Product, Setting, Value
from opscore.errors import ConfigError

GROUP = "terminals.hosts"
"""Entry point group a package uses to add a kind of terminal."""
BUILTIN = ("tmux", "konsole", "vscode")
AUTO = "auto"

# Compatibility with the published VS Code extension, which reads this path (and the payload
# key in ``vscode.py``). ``CLAUDE_HOME`` moved the file before it had a setting of its own.
DEFAULT_INBOX = "~/.claude/vscode-inbox.jsonl"
OLD_INBOX_HOME = "CLAUDE_HOME"


def seconds(value: Any) -> float:
    found = config.number(value)
    if not math.isfinite(found) or found < 0:
        raise ValueError("expected a number of seconds, 0 or more")
    return found


def timeout(value: Any) -> float:
    found = seconds(value)
    if not found:
        raise ValueError("expected more than 0 seconds")
    return found


def count(value: Any) -> int:
    found = config.integer(value)
    if found < 0:
        raise ValueError("expected 0 or more")
    return found


def size(value: Any) -> int:
    found = config.integer(value)
    if found < 1:
        raise ValueError("expected 1 or more")
    return found


def pattern(value: Any) -> str:
    found = config.text(value)
    if not found.strip():  # an empty pattern matches every process on the machine
        raise ValueError("expected a pattern")
    try:
        re.compile(found)
    except re.error as exc:
        raise ValueError(f"not a pattern: {exc}") from exc
    return found


def program(value: Any) -> str:
    found = config.text(value).strip()
    if not found:
        raise ValueError("expected a program name or path")
    return found


def plugins() -> dict[str, EntryPoint]:
    """Hosts other packages offer. A built-in name cannot be taken over."""
    return {p.name: p for p in entry_points(group=GROUP) if p.name not in BUILTIN}


def _check_names(names: tuple[str, ...]) -> None:
    known = {*BUILTIN, *plugins()}
    for name in names:
        if name not in known:
            raise ValueError(f"unknown host {name!r} (known: {', '.join(sorted(known))})")


def host_names(value: Any) -> tuple[str, ...]:
    found = tuple(dict.fromkeys(config.words(value)))
    _check_names(found)
    return found


def opener(value: Any) -> str:
    found = program(value)
    if found != AUTO:
        _check_names((found,))
    return found


PRODUCT = Product(
    "terminals",
    (
        Setting("hosts", host_names, BUILTIN, "Hosts to try, in order.", "TERMINALS_HOSTS"),
        Setting(
            "open_in",
            opener,
            AUTO,
            "Where `open` opens: a host name, or auto (VS Code when running, else a window).",
            "TERMINALS_OPEN_IN",
        ),
        Setting(
            "settle_base",
            seconds,
            0.8,
            "Seconds between typing a text and pressing Enter, plus 1 per 1000 characters.",
            "TERMINALS_SETTLE_BASE",
        ),
        Setting(
            "settle_max",
            seconds,
            3.0,
            "The longest that wait can get, in seconds.",
            "TERMINALS_SETTLE_MAX",
        ),
        Setting(
            "retries",
            count,
            4,
            "How many times to check that the text was taken, pressing Enter again if not.",
            "TERMINALS_RETRIES",
        ),
        Setting(
            "recheck",
            seconds,
            1.5,
            "Seconds between those checks.",
            "TERMINALS_RECHECK",
        ),
        Setting(
            "tmux_timeout",
            timeout,
            10.0,
            "Seconds a tmux command may take.",
            "TERMINALS_TMUX_TIMEOUT",
        ),
        Setting(
            "pane_width",
            size,
            200,
            "Columns of a detached tmux session.",
            "TERMINALS_PANE_WIDTH",
        ),
        Setting(
            "pane_height", size, 50, "Rows of a detached tmux session.", "TERMINALS_PANE_HEIGHT"
        ),
        Setting(
            "qdbus",
            config.text,
            "",
            "The qdbus program; empty finds qdbus6, then qdbus.",
            "TERMINALS_QDBUS",
        ),
        Setting("konsole", program, "konsole", "The konsole program.", "TERMINALS_KONSOLE"),
        Setting(
            "vscode_process",
            pattern,
            "/usr/share/code/code",
            "Command-line pattern (pgrep -f) that says VS Code is running.",
            "TERMINALS_VSCODE_PROCESS",
        ),
        Setting(
            "vscode_names",
            config.words,
            ("code",),
            "Process names of VS Code, looked for among a process's ancestors.",
            "TERMINALS_VSCODE_NAMES",
        ),
        Setting(
            "vscode_inbox",
            config.path,
            DEFAULT_INBOX,
            "The file the VS Code extension reads.",
            "TERMINALS_VSCODE_INBOX",
        ),
    ),
)


@dataclass(frozen=True)
class Settings:
    """The resolved values, typed. Defaults live in :data:`PRODUCT`, nowhere else."""

    hosts: tuple[str, ...]
    open_in: str
    settle_base: float
    settle_max: float
    retries: int
    recheck: float
    tmux_timeout: float
    pane_width: int
    pane_height: int
    qdbus: str
    konsole: str
    vscode_process: str
    vscode_names: tuple[str, ...]
    vscode_inbox: Path


def resolve(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    """Every value with its source."""
    env = os.environ if environ is None else environ
    found = PRODUCT.load(options=options, environ=env)
    if found.values["vscode_inbox"].source != "default":
        return found
    # An empty variable is unset: ``Path("")`` is the working directory, and the inbox was
    # once written there.
    inbox = Value(Path(DEFAULT_INBOX).expanduser(), "default")
    if home := env.get(OLD_INBOX_HOME, "").strip():
        try:
            base = config.path(home)
        except ValueError as exc:
            raise ConfigError(
                f"{OLD_INBOX_HOME}: {exc}", detail="or set TERMINALS_VSCODE_INBOX"
            ) from exc
        inbox = Value(
            base / Path(DEFAULT_INBOX).name, f"env {OLD_INBOX_HOME}", "use TERMINALS_VSCODE_INBOX"
        )
    return replace(found, values={**found.values, "vscode_inbox": inbox})


def settings(found: Config) -> Settings:
    return Settings(**{s.key: found[s.key] for s in PRODUCT.settings})


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    return settings(resolve(options=options, environ=environ))


_provider: ContextVar[Callable[[], Settings]] = ContextVar("terminals_settings", default=load)


def current() -> Settings:
    """The settings in force now."""
    return _provider.get()()


def use(provider: Callable[[], Settings]) -> None:
    """Take settings from ``provider`` in this context instead of reading them each time."""
    _provider.set(provider)
