"""Where warden keeps its state, and how it tells a live holder from a dead one.

State lives under ``$XDG_RUNTIME_DIR/warden/``: a tmpfs of the user's, gone at logout, so
nothing survives a reboot to be mistaken for a holder. Unset, warden refuses: ``/tmp`` would be
shared with every user, and a lock there is a lock anyone can hold.

A holder is a pid **and its start time** (``/proc/<pid>/stat`` field 22): a pid alone is reused,
and a record that outlived its process would then name a stranger as the holder.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError

VARIABLE = "XDG_RUNTIME_DIR"
OVERRIDE = "WARDEN_RUNTIME_DIR"
"""Where state goes instead, whole: for a trial apart from the machine's real leases. Moving
``XDG_RUNTIME_DIR`` for that would also move the user bus ``systemctl --user`` talks to."""


def root(environ: Mapping[str, str] | None = None) -> Path:
    """``$XDG_RUNTIME_DIR/warden`` (or ``$WARDEN_RUNTIME_DIR``), made private; refused when
    neither is set."""
    env = os.environ if environ is None else environ
    override = env.get(OVERRIDE, "").strip()
    if override:
        if not Path(override).is_absolute():
            raise ConfigError(f"{OVERRIDE} must be an absolute path, got {override!r}")
        found = Path(override)
        found.mkdir(mode=0o700, parents=True, exist_ok=True)
        return found
    base = env.get(VARIABLE, "").strip()
    if not base or not Path(base).is_absolute():
        raise ConfigError(
            f"{VARIABLE} is not set: warden keeps its leases under $XDG_RUNTIME_DIR/warden",
            detail="run inside a login session (systemd sets it), or export XDG_RUNTIME_DIR "
            "to a private directory of yours",
        )
    found = Path(base) / "warden"
    found.mkdir(mode=0o700, parents=True, exist_ok=True)
    return found


def started(pid: int) -> int | None:
    """When ``pid`` started, in clock ticks since boot; ``None`` when there is no such process."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    # The command name (field 2) is in parentheses and may hold spaces or parentheses itself.
    fields = stat[stat.rindex(")") + 2 :].split()
    return int(fields[19])


def alive(pid: int, start: int | None) -> bool:
    """``pid`` is still the process that was recorded."""
    now = started(pid)
    return now is not None and (start is None or now == start)


def me(pid: int | None = None) -> dict[str, Any]:
    """The holder fields of ``pid`` (this process by default)."""
    found = os.getpid() if pid is None else pid
    return {"pid": found, "start": started(found)}


def write(target: Path, data: Mapping[str, Any]) -> None:
    """Write ``data`` whole or not at all: a reader never sees half a record."""
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    partial.write_text(json.dumps(dict(data)))
    partial.replace(target)


def read(target: Path) -> dict[str, Any] | None:
    try:
        found = json.loads(target.read_text())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def records(directory: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    """The records in ``directory`` whose holder lives; the others are deleted on the way."""
    if not directory.is_dir():
        return
    for target in sorted(directory.glob("*.json")):
        found = read(target)
        if found is None or not alive(int(found.get("pid", 0)), found.get("start")):
            target.unlink(missing_ok=True)
            continue
        yield target, found


def age(since: float, now: float | None = None) -> str:
    """``3m12s``: how long ago ``since`` was."""
    left = max(0, int((time.time() if now is None else now) - since))
    hours, rest = divmod(left, 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m{seconds:02d}s" if minutes else f"{seconds}s"


def stamp(when: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when))
