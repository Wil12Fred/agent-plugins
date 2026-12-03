"""Drive the terminal that hosts a process, whichever terminal that is.

Knows nothing about what runs inside it: a caller passes a pid and text, and — when it can
tell whether its program took the text — an ``unsent`` check.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from terminals import konsole, vscode
from terminals.konsole import Konsole
from terminals.process import ancestors, comm, terminate
from terminals.submit import Unsent
from terminals.tmux import Tmux, TmuxPane
from terminals.vscode import VSCode


class Host(Protocol):
    """One kind of terminal. ``target`` is whatever its own ``find`` returned."""

    @property
    def name(self) -> str: ...
    def find(self, pid: int, family: set[int]) -> Any | None: ...
    def describe(self, target: Any) -> str: ...
    def send(self, target: Any, message: str, unsent: Unsent | None) -> tuple[bool, str]: ...
    def interrupt(self, target: Any) -> str: ...


HOSTS: tuple[Host, ...] = (TmuxPane(), Konsole(), VSCode())
"""In order of reliability: tmux ``send-keys`` (precise, focus-independent, Wayland-safe),
Konsole D-Bus ``sendText`` (no focus needed), then the VS Code extension."""


def locate(pid: int, hosts: tuple[Host, ...] | None = None) -> tuple[Host, Any] | None:
    """The terminal hosting ``pid`` and its handle there."""
    family = set(ancestors(pid))
    for host in HOSTS if hosts is None else hosts:
        target = host.find(pid, family)
        if target is not None:
            return host, target
    return None


def send(
    pid: int,
    message: str,
    *,
    unsent: Unsent | None = None,
    dry_run: bool = False,
    hosts: tuple[Host, ...] | None = None,
) -> tuple[bool, str]:
    """Type ``message`` + Enter into the terminal running ``pid``.

    The message is collapsed to a single line first: an embedded newline inserts a line in
    the TUI instead of submitting the prompt.
    """
    found = locate(pid, hosts)
    if found is None:
        names = sorted({comm(p) for p in ancestors(pid)})
        return False, (
            f"no injection route for pid {pid} (host: {names}). Run the session in tmux/Konsole, "
            "or install the VS Code bridge extension."
        )
    host, target = found
    if dry_run:
        return True, host.describe(target)
    return host.send(target, " ".join(message.split()), unsent)


def interrupt(pid: int, hosts: tuple[Host, ...] | None = None) -> tuple[bool, str]:
    """Send ESC to the terminal running ``pid``."""
    found = locate(pid, hosts)
    if found is None:
        return False, "stop no soportado para este terminal (usa tmux/Konsole/VS Code-bridge)"
    host, target = found
    return True, host.interrupt(target)


def open_terminal(
    command: str, cwd: Path, *, name: str, terminal: str = "auto"
) -> tuple[bool, str]:
    """Run ``command`` in a NEW visible terminal; ``auto`` prefers a VS Code tab."""
    target = terminal
    if target == "auto":
        target = "vscode" if vscode.running() else "konsole"
    try:
        if target == "vscode":
            vscode.open_tab(command, cwd, name)
            return True, "VS Code (nueva pestaña)"
        konsole.open_window(command, cwd)
    except OSError as exc:
        return False, f"No pude abrir terminal ({target}): {exc}"
    return True, "Konsole"


__all__ = [
    "HOSTS",
    "Host",
    "Tmux",
    "Unsent",
    "ancestors",
    "comm",
    "interrupt",
    "locate",
    "open_terminal",
    "send",
    "terminate",
]
