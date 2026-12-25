"""Drive the terminal that hosts a process, whichever terminal that is.

Knows nothing about what runs inside it: a caller passes a pid and text, and — when it can
tell whether its program took the text — an ``unsent`` check.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Any

from opscore.said import said

from terminals import config, vscode
from terminals.hosts import HOSTS, Host, enabled
from terminals.process import ancestors, comm, terminate
from terminals.submit import Unsent
from terminals.tmux import Tmux


def locate(pid: int, hosts: tuple[Host, ...] | None = None) -> tuple[Host, Any] | None:
    """The terminal hosting ``pid`` and its handle there."""
    family = set(ancestors(pid))
    for host in enabled() if hosts is None else hosts:
        target = host.find(pid, family)
        if target is not None:
            return host, target
    return None


PIECE = 400
"""The most characters typed at once. A TUI can take more in one burst as a paste, and hand its
program a pasted text in place of what a person typed: 1518 characters typed at once came so,
the same in pieces of 400 as typed (measured in tmux, Konsole and VS Code)."""


def _plain(text: str) -> str:
    """``text`` with no control character but the white space: an ESC in it would be a key."""
    return "".join(c for c in text if c in "\t\n\r" or unicodedata.category(c) != "Cc")


def pieces(message: str, newline: str = "") -> list[str]:
    """What is typed for ``message``, in order, none longer than :data:`PIECE`.

    With no ``newline`` the message is one line: a line break typed as one would submit what came
    before it. ``newline`` is the key that starts a new line in the program's input box, which
    only the program's own package knows; with it the lines stay, and so do their indents and the
    blank lines between them.
    """
    text = _plain(message).expandtabs(4)
    if not newline:
        lines = [" ".join(text.split())]
    else:
        lines = [
            line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        ]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
    typed: list[str] = []
    for number, line in enumerate(lines):
        if number:
            typed.append(newline)
        typed += [line[at : at + PIECE] for at in range(0, len(line), PIECE)]
    return typed or [""]


def send(
    pid: int,
    message: str,
    *,
    unsent: Unsent | None = None,
    dry_run: bool = False,
    hosts: tuple[Host, ...] | None = None,
    newline: str = "",
    keys: bool = False,
) -> tuple[bool, str]:
    """Type ``message`` + Enter into the terminal running ``pid``, as :func:`pieces` says.

    A host with ``send_pieces(target, pieces, unsent)`` is given them one by one; any other is
    given them joined, at once. ``keys``: ``message`` is keys its program's own package made, an
    arrow's ESC in them: they go as they are, in one piece. Measured: a form's arrows typed as a
    message lost their ESC and were written down as its answer, ``[D[D[B[A`` (2026-12-25).
    """
    found = locate(pid, hosts)
    if found is None:
        return False, f"no injection route for pid {pid}: {no_route(pid, hosts)}"
    host, target = found
    if dry_run:
        return True, host.describe(target)
    typed = [message] if keys else pieces(message, newline)
    one_by_one = getattr(host, "send_pieces", None)
    if callable(one_by_one):
        sent: tuple[bool, str] = one_by_one(target, typed, unsent)
        return sent
    return host.send(target, "".join(typed), unsent)


def interrupt(pid: int, hosts: tuple[Host, ...] | None = None) -> tuple[bool, str]:
    """Send ESC to the terminal running ``pid``."""
    found = locate(pid, hosts)
    if found is None:
        return False, said(
            "cannot interrupt pid {pid}: {why}",
            "terminals.no_interrupt",
            pid=pid,
            why=no_route(pid, hosts),
        )
    host, target = found
    try:
        return True, host.interrupt(target)
    except OSError as exc:
        return False, said(
            "could not interrupt pid {pid}: {why}", "terminals.interrupt_failed", pid=pid, why=exc
        )


def press(pid: int, keys: str, hosts: tuple[Host, ...] | None = None) -> tuple[bool, str]:
    """Press ``keys`` in the terminal running ``pid``, with no Enter after them: whatever waits in
    its input box stays there."""
    found = locate(pid, hosts)
    give = getattr(found[0], "press", None) if found else None
    if found is None or give is None:
        return False, f"no terminal of pid {pid} takes single keys"
    try:
        return True, give(found[1], keys)
    except OSError as exc:
        return False, str(exc)


def screen(pid: int, hosts: tuple[Host, ...] | None = None) -> str | None:
    """What the terminal running ``pid`` shows now; ``None`` when it cannot be read."""
    found = locate(pid, hosts)
    give = getattr(found[0], "screen", None) if found else None
    return (give(found[1]) or None) if found and give else None


def no_route(pid: int, hosts: tuple[Host, ...] | None = None) -> str:
    """Why nothing hosts ``pid``, and what would."""
    chain = sorted({name for p in ancestors(pid) if (name := comm(p))})
    tried = [h.name for h in (enabled() if hosts is None else hosts)]
    return (
        f"its ancestors are {chain} and none of the enabled hosts {tried} has it. Run it in "
        "tmux or Konsole, install the VS Code extension, or enable another host."
    )


def open_terminal(
    command: str, cwd: Path, *, name: str, terminal: str = "auto"
) -> tuple[bool, str]:
    """Run ``command`` in a NEW visible terminal.

    ``auto`` follows the ``open_in`` setting; when that is ``auto`` too, a VS Code tab if VS
    Code is running, else the first enabled host that can open a window.
    """
    openers = {h.name: h for h in enabled() if callable(getattr(h, "open", None))}
    target = config.current().open_in if terminal == config.AUTO else terminal
    if target == config.AUTO:
        # tmux is a detached host, not a visible window; use it only when the caller asks
        # for ``terminal="tmux"`` explicitly.
        windows = [n for n in openers if n not in {"tmux", "vscode"}]
        tab = "vscode" in openers and (not windows or vscode.running())
        target = "vscode" if tab else next(iter(windows), "")
    if target not in openers:
        return False, said(
            "cannot open a terminal in {target}; enabled hosts that can: {hosts}",
            "terminals.cannot_open",
            target=repr(target or "any host"),
            hosts=sorted(openers),
        )
    opener: Any = openers[target]
    try:
        where: str = opener.open(command, cwd, name)
    except OSError as exc:
        return False, said(
            "could not open a terminal ({target}): {why}",
            "terminals.open_failed",
            target=target,
            why=exc,
        )
    return True, where


__all__ = [
    "HOSTS",
    "Host",
    "Tmux",
    "Unsent",
    "ancestors",
    "comm",
    "enabled",
    "interrupt",
    "locate",
    "no_route",
    "PIECE",
    "open_terminal",
    "pieces",
    "press",
    "screen",
    "send",
    "terminate",
]
