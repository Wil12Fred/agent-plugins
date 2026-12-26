"""Spare TCP ports and scratch state, for a session that starts its own instance of a service.

A port is handed out from ``[ports] range`` when it is bindable on loopback and nobody holds
it, and is held until its holder process exits or ``warden release`` gives it back. The holder
is ``--pid`` (by default the process that ran ``warden``: the session's shell), because warden
itself exits as soon as it answers. Handing out is done under one lock, so two sessions asking
at once never get the same port.
"""

from __future__ import annotations

import fcntl
import os
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

from opscore.errors import BridgeError, ValidationError

from warden import runtime
from warden.config import NAME, Ports


class NoPortError(BridgeError):
    exit_code = 75


def bindable(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _base(root: Path) -> Path:
    found = root / "ports"
    found.mkdir(mode=0o700, parents=True, exist_ok=True)
    return found


def held(root: Path) -> list[dict[str, Any]]:
    """Ports held now; those whose holder is gone are given back on the way."""
    return sorted((r for _, r in runtime.records(_base(root))), key=lambda r: int(r.get("port", 0)))


def lease(
    root: Path,
    span: Ports,
    *,
    who: str,
    pid: int,
    count: int = 1,
    now: float,
    free: Callable[[int], bool] = bindable,
) -> list[int]:
    """``count`` ports of ``span`` held for ``pid``."""
    if count < 1:
        raise ValidationError("--count is 1 or more")
    holder = runtime.me(pid)
    if holder["start"] is None:
        raise ValidationError(f"--pid {pid}: no such process to hold the ports")
    base = _base(root)
    fd = os.open(base / ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        taken = {int(r["port"]) for r in held(root)}
        found: list[int] = []
        for port in range(span.low, span.high + 1):
            if port not in taken and free(port):
                found.append(port)
                if len(found) == count:
                    break
        if len(found) < count:
            raise NoPortError(
                f"{count} free port(s) wanted, {len(found)} in {span.low}-{span.high}: "
                f"{len(taken)} held",
                detail="release some (`warden release <port>`), or widen [ports] range",
            )
        for port in found:
            runtime.write(base / f"{port}.json", {**holder, "port": port, "who": who, "since": now})
    finally:
        os.close(fd)
    return found


def release(root: Path, ports: list[int]) -> list[int]:
    """Give ``ports`` back; returns those that were held."""
    base = _base(root)
    gone = []
    for port in ports:
        target = base / f"{port}.json"
        if target.exists():
            target.unlink()
            gone.append(port)
    return gone


def scratch(root: Path, name: str, *, who: str, now: float) -> tuple[Path, bool]:
    """A private directory for a test instance's state: ``(path, made_now)``."""
    if not NAME.match(name):
        raise ValidationError(f"{name!r} is not a scratch name: letters, digits, '.', '_', '-'")
    found = root / "scratch" / name
    made = not found.exists()
    found.mkdir(mode=0o700, parents=True, exist_ok=True)
    if made:
        runtime.write(root / "scratch" / f".{name}.json", {"who": who, "since": now})
    return found, made


def scratches(root: Path) -> list[dict[str, Any]]:
    base = root / "scratch"
    if not base.is_dir():
        return []
    rows = []
    for p in sorted(base.iterdir()):
        if p.is_dir():
            said = runtime.read(base / f".{p.name}.json") or {}
            rows.append({"name": p.name, "path": str(p), **said})
    return rows
