"""Leases: ``flock`` on files under the runtime dir, so a lease dies with its process.

A resource is a name. ``shared`` leases coexist (builds reading a checkout); an ``exclusive``
one waits for every holder and holds every other off (a pull, a restart). A waiting exclusive
lease holds a *gate* that new shared leases pass through, so a stream of readers cannot starve
a writer: a reader that arrives after a waiting writer goes after it.

Beside each lock, one record per holder says who, pid, since and command. The lock is the truth
and the record its caption: a record whose process is gone is deleted when it is next read.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from opscore.errors import BridgeError, ValidationError

from warden import runtime
from warden.config import NAME
from warden.machine import Clock, RealClock

POLL = 0.2
"""How often a waiting lease tries again. ``flock`` is tried without blocking so a wait can be
bounded, reported and given up."""


class Mode(StrEnum):
    SHARED = "shared"
    EXCLUSIVE = "exclusive"


class BusyError(BridgeError):
    """A lease was not had within the wait given: the message names who holds it."""

    exit_code = 75  # EX_TEMPFAIL: try again later


def check(resource: str) -> str:
    if not NAME.match(resource):
        raise ValidationError(
            f"{resource!r} is not a resource name: letters, digits, '.', '_' and '-'"
        )
    return resource


def where(root: Path, resource: str) -> Path:
    return root / "leases" / check(resource)


@dataclass
class Held:
    """A lease this process holds. Closing it releases it."""

    resource: str
    mode: Mode
    record: Path
    fd: int
    waited: float = 0.0
    released: bool = field(default=False, repr=False)

    def release(self) -> None:
        if self.released:
            return
        self.released = True
        self.record.unlink(missing_ok=True)
        os.close(self.fd)


def holders(root: Path, resource: str) -> list[dict[str, Any]]:
    """Who holds or waits for ``resource`` now, oldest first."""
    found = [r for _, r in runtime.records(where(root, resource) / "holders")]
    return sorted(found, key=lambda r: float(r.get("since", 0)))


def everything(root: Path) -> list[dict[str, Any]]:
    """Every live holder and waiter of every resource."""
    base = root / "leases"
    if not base.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for directory in sorted(p for p in base.iterdir() if p.is_dir()):
        rows += [{"resource": directory.name, **r} for r in holders(root, directory.name)]
    return rows


def describe(found: Sequence[dict[str, Any]], now: float | None = None) -> str:
    held = [r for r in found if r.get("state") == "held"] or list(found)
    if not held:
        return "nobody recorded (a holder that predates its record, or one just leaving)"
    return "; ".join(
        f"{r.get('mode')} by {r.get('who')} (pid {r.get('pid')}, since "
        f"{runtime.stamp(float(r.get('since', 0)))}, {runtime.age(float(r.get('since', 0)), now)}"
        f"{', ' + r['command'] if r.get('command') else ''})"
        for r in held
    )


def _try(fd: int, kind: int) -> bool:
    try:
        fcntl.flock(fd, kind | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _open(target: Path) -> int:
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return os.open(target, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)


_SAFE = re.compile(r"[^A-Za-z0-9._-]")


def acquire(
    root: Path,
    resource: str,
    mode: Mode,
    *,
    who: str,
    command: str = "",
    wait: float | None = None,
    clock: Clock | None = None,
    on_wait: Callable[[list[dict[str, Any]], float], None] | None = None,
    every: float = 30.0,
) -> Held:
    """Take ``resource`` in ``mode``, waiting at most ``wait`` seconds (``None``: as long as it
    takes). ``on_wait`` is told who holds it when the wait starts and every ``every`` seconds.

    Raises:
        BusyError: the wait ran out; the message names the holders.
    """
    clock = clock or RealClock()
    base = where(root, resource)
    lock = _open(base / "lock")
    gate = _open(base / "gate")
    token = f"{os.getpid()}-{_SAFE.sub('', str(time.monotonic_ns()))}"
    record = base / "holders" / f"{token}.json"
    entry: dict[str, Any] = {
        **runtime.me(),
        "who": who,
        "mode": str(mode),
        "since": clock.now(),
        "command": command,
        "state": "waiting",
    }
    start = clock.now()
    told = -1.0
    recorded = False
    try:
        while True:
            if mode is Mode.EXCLUSIVE:
                # Held while waiting, so readers who come later queue behind this writer.
                if _try(gate, fcntl.LOCK_EX) and _try(lock, fcntl.LOCK_EX):
                    break
            elif _try(gate, fcntl.LOCK_SH):
                got = _try(lock, fcntl.LOCK_SH)
                fcntl.flock(gate, fcntl.LOCK_UN)
                if got:
                    break
            waited = clock.now() - start
            if not recorded:
                runtime.write(record, entry)
                recorded = True
            if on_wait is not None and (told < 0 or waited - told >= every):
                told = waited
                on_wait(holders(root, resource), waited)
            if wait is not None and waited >= wait:
                raise BusyError(
                    f"{resource}: not had {mode} within {wait:g} s; held "
                    + describe(holders(root, resource), clock.now()),
                    detail="try again later, or ask the holder",
                )
            clock.sleep(POLL)
    except BaseException:
        record.unlink(missing_ok=True)
        os.close(lock)
        os.close(gate)
        raise
    os.close(gate)  # an exclusive holder's gate goes with it: readers wait on the lock now
    entry.update(state="held", since=clock.now())
    runtime.write(record, entry)
    return Held(resource, mode, record, lock, clock.now() - start)


@contextlib.contextmanager
def holding(
    root: Path,
    wanted: Sequence[tuple[str, Mode]],
    **options: Any,
) -> Iterator[list[Held]]:
    """Hold every lease of ``wanted``, taken in the order given, released in reverse."""
    taken: list[Held] = []
    try:
        for resource, mode in wanted:
            taken.append(acquire(root, resource, mode, **options))
        yield taken
    finally:
        for held in reversed(taken):
            held.release()
