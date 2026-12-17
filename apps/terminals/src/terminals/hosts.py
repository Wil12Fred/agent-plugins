"""The kinds of terminal there are, and which of them are in use."""

from __future__ import annotations

from typing import Any, Protocol

from opscore.errors import ConfigError

from terminals import config
from terminals.konsole import Konsole
from terminals.submit import Unsent
from terminals.tmux import TmuxPane
from terminals.vscode import VSCode


class Host(Protocol):
    """One kind of terminal. ``target`` is whatever its own ``find`` returned.

    ``interrupt`` raises ``OSError`` when the key did not go. Optional, looked up by name:
    ``available() -> bool`` (usable on this machine) and ``open(command, cwd, name) -> str``
    (a new terminal, or ``OSError``), ``press(target, keys) -> str`` (keys with no Enter, or
    ``OSError``) and ``screen(target) -> str`` (what it shows; ``""``: it cannot be read).
    """

    @property
    def name(self) -> str: ...
    def find(self, pid: int, family: set[int]) -> Any | None: ...
    def describe(self, target: Any) -> str: ...
    def send(self, target: Any, message: str, unsent: Unsent | None) -> tuple[bool, str]: ...
    def interrupt(self, target: Any) -> str: ...


REQUIRED = ("find", "describe", "send", "interrupt")

HOSTS: tuple[Host, ...] = (TmuxPane(), Konsole(), VSCode())
"""The built-in ones, in order of reliability: tmux ``send-keys`` (precise, focus-independent,
Wayland-safe), Konsole D-Bus ``sendText`` (no focus needed), then the VS Code extension."""


def load(name: str) -> Host:
    """The host called ``name``; one that cannot be used is an error that says why."""
    for host in HOSTS:
        if host.name == name:
            return host
    point = config.plugins().get(name)
    if point is None:
        raise ConfigError(f"unknown host {name!r}", detail="see `terminals hosts`")
    try:
        found: Host = point.load()
    except Exception as exc:  # any fault in somebody else's module
        raise ConfigError(
            f"host {name!r} ({point.value}) does not load: {exc}",
            detail="fix or uninstall the package, or remove it from `hosts`",
        ) from exc
    missing = [m for m in REQUIRED if not callable(getattr(found, m, None))]
    if missing:
        raise ConfigError(f"host {name!r} ({point.value}) has no {', '.join(missing)}")
    return found


def enabled() -> tuple[Host, ...]:
    """The configured hosts, in their order."""
    return tuple(load(name) for name in config.current().hosts)


def known() -> list[dict[str, Any]]:
    """Every host there is: in use or not, usable on this machine or not."""
    order = config.current().hosts
    rows: list[dict[str, Any]] = []
    for name in [*order, *(n for n in (*config.BUILTIN, *config.plugins()) if n not in order)]:
        problem = ""
        available: bool | None = None
        try:
            check = getattr(load(name), "available", None)
            available = bool(check()) if check else None
        except ConfigError as exc:
            available, problem = False, exc.message
        rows.append(
            {
                "name": name,
                "enabled": name in order,
                "order": order.index(name) + 1 if name in order else None,
                "source": "built in" if name in config.BUILTIN else "plugin",
                "available": available,
                "problem": problem,
            }
        )
    return rows
