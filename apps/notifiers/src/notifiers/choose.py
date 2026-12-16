"""The settings that say where a message goes, for any product, and the place they name."""

from __future__ import annotations

from typing import Any

from opscore import config
from opscore.config import Config, Setting
from opscore.errors import ConfigError

from notifiers import runner
from notifiers.places import Command, KdeConnect, Notifier, Silent

KINDS = ("kdeconnect", "command", "none")


def _optional(value: Any) -> str | None:
    return config.text(value).strip() or None


def _kind(value: Any) -> str | None:
    """Three states: unset (``None``); ``none`` is the deliberate "do not push"."""
    found = _optional(value)
    if found is not None and (found := found.lower()) not in KINDS:
        raise ValueError(f"expected one of {', '.join(KINDS)}")
    return found


def settings(prefix: str) -> tuple[Setting, ...]:
    """The four of them, each read from ``<prefix>_<KEY>`` too."""
    return tuple(
        Setting(key, parse, default, help, f"{prefix}_{key.upper()}")
        for key, parse, default, help in (
            (
                "notifier",
                _kind,
                None,
                "Where a push goes: kdeconnect, command or none. Unset: refused.",
            ),
            ("kdeconnect", config.program, "kdeconnect-cli", "The KDE Connect CLI."),
            (
                "kde_device",
                _optional,
                None,
                "The KDE Connect device id (`kdeconnect-cli -a`). Unset: the one reachable device.",
            ),
            (
                "notify_command",
                _optional,
                None,
                "For notifier = command: a shell command; the message is $1, what it opens $2.",
            ),
        )
    )


def chosen(found: Config, prefix: str, *, required: bool) -> Notifier | None:
    """The configured place; ``required`` refuses an unset one, and a missing program."""
    kind = found["notifier"]
    if kind is None:
        if required:
            raise ConfigError(
                f"notifier is not set: set {prefix}_NOTIFIER",
                detail="kdeconnect, command, or none to push nothing",
            )
        return None
    if kind == "kdeconnect":
        program = found["kdeconnect"]
        if required:
            program = runner.locate(program, f"{prefix}_KDECONNECT")
        return KdeConnect(program, runner.run, found["kde_device"], variable=f"{prefix}_KDE_DEVICE")
    if kind == "command":
        return Command(found.need("notify_command"), runner.run)
    return Silent()
