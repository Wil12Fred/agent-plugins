"""Which process is at the other end of a local connection: the caller nobody has to state.

A session opened by hand carries no signed name (:mod:`agent_sessions.caller`). Its program
still opens the connection itself, and the kernel knows which process holds that socket, so a
session on this machine is recognised without a secret and without trusting what it says. A
command the session runs has a process of its own and is not taken for it; neither is a program
started from it, as walking up its parents would do.

An engine's program may also name the thread in each call (``_meta.threadId``): one that answers
with no terminal has no process a listing knows. That word is believed only from a process of
that program.

Linux only (``/proc``); elsewhere, and for another account's process, nobody is recognised.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROC = Path("/proc")
THREAD = "threadId"


@dataclass(frozen=True)
class Peer:
    """A process, the name of its program, and the thread it says it calls from (or ``""``)."""

    pid: int
    program: str
    thread: str = ""


def _inodes(client: int, server: int, proc: Path) -> set[str]:
    """The socket whose own port is ``client`` and which talks to ``server``."""
    found: set[str] = set()
    for table in ("net/tcp", "net/tcp6"):
        try:
            lines = (proc / table).read_text(encoding="ascii").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            part = line.split()
            own, other = (int(part[n].rsplit(":", 1)[1], 16) for n in (1, 2))
            if (own, other) == (client, server) and part[9] != "0":
                found.add(part[9])
    return found


def _holders(inodes: set[str], proc: Path) -> set[int]:
    wanted = {f"socket:[{inode}]" for inode in inodes}
    found: set[int] = set()
    for folder in proc.glob("[0-9]*"):
        try:
            if any(str(fd.readlink()) in wanted for fd in (folder / "fd").iterdir()):
                found.add(int(folder.name))
        except OSError:  # another account's, or gone, or a descriptor that closed meanwhile
            continue
    return found


def of(
    client: tuple[str, int] | None, server: int | None, thread: str = "", *, proc: Path = PROC
) -> Peer | None:
    """The process that opened the connection; ``None`` when it is not of this machine, or is
    held by several and which one speaks is not known."""
    if not client or not server:
        return None
    try:
        if not ipaddress.ip_address(client[0]).is_loopback:
            return None
    except ValueError:
        return None
    inodes = _inodes(client[1], server, proc)
    holders = _holders(inodes, proc) if inodes else set()
    if len(holders) != 1:
        return None
    pid = holders.pop()
    try:
        program = (proc / str(pid) / "cmdline").read_bytes().split(b"\0")[0]
    except OSError:
        return None
    return Peer(pid, Path(program.decode(errors="replace")).name, thread)


def row_of(peer: Peer | None, rows: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The listed session ``peer`` is: the one its program names, else the one its process has
    open. A thread that is open in another process is not this one's."""
    if peer is None:
        return None
    listed = list(rows)
    if peer.thread:
        return next(
            (
                r
                for r in listed
                if r.get("sid") == peer.thread
                and r.get("engine") == peer.program
                and r.get("pid") in (None, peer.pid)
            ),
            None,
        )
    mine = [r for r in listed if r.get("pid") == peer.pid]
    return mine[0] if len(mine) == 1 else None
