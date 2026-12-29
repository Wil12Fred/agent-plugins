"""Heavy jobs: a fair queue, slots per side, and the machine's headroom, before a job starts.

Each side (``--side``, or ``WARDEN_SIDE``) has its own slots: ``[heavy] slots`` for jobs that
name none, ``[heavy.sides] NAME = N`` for each named one. The thresholds are the machine's and
shared by every side. A job takes a ticket on arrival; only the oldest live ticket of its side
may start, so the queue is first come, first served, and a job that dies leaves it.

The head of the queue starts when every threshold is green **and** its slots are free. Slots
are ``flock``s, so a job killed in any way gives them back.
"""

from __future__ import annotations

import fcntl
import os
import shlex
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError, ValidationError

from warden import runtime
from warden.config import NAME, Heavy
from warden.machine import Host

DEFAULT_SIDE = "default"
SIDE_VARIABLE = "WARDEN_SIDE"


@dataclass(frozen=True)
class Need:
    slots: int = 1
    mem_gb: float = 0.0
    gpu_mem_gb: float | None = None


def side_of(heavy: Heavy, given: str | None) -> tuple[str, int]:
    """The side a job runs on and how many slots it has."""
    if not given:
        return DEFAULT_SIDE, heavy.slots
    if not NAME.match(given):
        raise ValidationError(f"{given!r} is not a side name")
    if given not in heavy.sides:
        raise ConfigError(
            f"side {given!r} is not declared under [heavy.sides]",
            detail="declared: " + (", ".join(sorted(heavy.sides)) or "none") + f" (or unset "
            f"--side and {SIDE_VARIABLE} for the [heavy] slots)",
        )
    return given, heavy.sides[given]


def blocked(heavy: Heavy, host: Host, need: Need) -> list[str]:
    """Why the machine has no room for a job now, one reason per threshold; ``[]``: it has."""
    reasons = []
    load = host.metrics.load1()
    if load > heavy.max_load:
        reasons.append(f"load {load:.1f} > max_load {heavy.max_load:g}")
    mem = host.metrics.mem_available_gb()
    want = max(heavy.min_mem_gb, need.mem_gb)
    if mem < want:
        reasons.append(f"MemAvailable {mem:.1f} GiB < {want:g} GiB")
    tmp = host.metrics.free_gb(heavy.tmp)
    if tmp < heavy.min_tmp_gb:
        reasons.append(f"{heavy.tmp} free {tmp:.1f} GiB < min_tmp_gb {heavy.min_tmp_gb:g}")
    if need.gpu_mem_gb is not None:
        gpu = host.metrics.gpu_free_gb()
        if gpu < need.gpu_mem_gb:
            reasons.append(f"GPU free {gpu:.1f} GiB < {need.gpu_mem_gb:g} GiB")
    return reasons


def now_metrics(heavy: Heavy | None, host: Host) -> dict[str, Any]:
    tmp = heavy.tmp if heavy else "/tmp"
    return {
        "load1": host.metrics.load1(),
        "mem_available_gb": round(host.metrics.mem_available_gb(), 1),
        "tmp": tmp,
        "tmp_free_gb": round(host.metrics.free_gb(tmp), 1),
        "cpus": os.cpu_count(),
    }


def _base(root: Path, side: str) -> Path:
    found = root / "heavy" / side
    (found / "queue").mkdir(mode=0o700, parents=True, exist_ok=True)
    return found


def ticket(root: Path, side: str, entry: dict[str, Any]) -> Path:
    """A place in the queue: the next number of the side's counter, taken under its lock."""
    base = _base(root, side)
    fd = os.open(base / "counter", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        raw = os.read(fd, 32).decode().strip()
        number = int(raw or 0) + 1
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, str(number).encode())
        target = base / "queue" / f"{number:012d}.json"
        runtime.write(target, {**entry, "ticket": number})
    finally:
        os.close(fd)
    return target


def queue(root: Path, side: str) -> list[dict[str, Any]]:
    """The live tickets of ``side``, first come first."""
    return [r for _, r in runtime.records(_base(root, side) / "queue")]


def running(root: Path, side: str) -> list[dict[str, Any]]:
    """The jobs that hold slots of ``side`` now."""
    base = _base(root, side)
    seen: dict[int, dict[str, Any]] = {}
    for _, r in runtime.records(base / "running"):
        seen.setdefault(int(r["pid"]), r)
    return list(seen.values())


def sides(root: Path) -> list[str]:
    base = root / "heavy"
    return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []


@dataclass
class Slots:
    fds: list[int]
    numbers: list[int]

    def release(self) -> None:
        for fd in self.fds:
            os.close(fd)
        self.fds = []


def take(root: Path, side: str, count: int, need: int) -> Slots | None:
    """``need`` of the side's ``count`` slots, all or none."""
    base = _base(root, side)
    got = Slots([], [])
    for i in range(1, count + 1):
        fd = os.open(base / f"slot{i}", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            continue
        got.fds.append(fd)
        got.numbers.append(i)
        if len(got.fds) == need:
            return got
    got.release()
    return None


def wrap(heavy: Heavy, argv: Sequence[str], *, scope: bool | None = None) -> tuple[list[str], str]:
    """The command as it runs: under ``nice`` and a systemd scope where configured and possible.

    Returns the command and a sentence saying what it runs under."""
    out = list(argv)
    said = []
    if heavy.nice is not None:
        out = ["nice", "-n", str(heavy.nice), *out]
        said.append(f"nice {heavy.nice}")
    props = []
    if heavy.cpu_weight is not None:
        props += ["-p", f"CPUWeight={heavy.cpu_weight}"]
    if heavy.memory_high is not None:
        props += ["-p", f"MemoryHigh={heavy.memory_high}"]
    if props:
        can = shutil.which("systemd-run") is not None if scope is None else scope
        if can:
            out = ["systemd-run", "--user", "--scope", "--quiet", "--collect", *props, "--", *out]
            said.append("a systemd scope with " + " ".join(props[1::2]))
        else:
            said.append(
                "no systemd scope (systemd-run not found): without "
                + " and ".join(p.split("=")[0] for p in props[1::2])
            )
    return out, ("under " + ", ".join(said)) if said else "as it is"


def admit(
    root: Path,
    heavy: Heavy,
    host: Host,
    *,
    side: str,
    count: int,
    need: Need,
    who: str,
    command: Sequence[str],
    say: Callable[[str], None],
) -> tuple[Slots, float, Path]:
    """Wait until this job is the head of its side's queue, the machine has room and its slots
    are free. Returns the slots, the seconds waited and the job's running record."""
    if need.slots > count:
        raise ValidationError(
            f"--slots {need.slots}: side {side} has {count} slot(s); the job would never start"
        )
    if need.gpu_mem_gb is not None:
        host.metrics.gpu_free_gb()  # refuses now, naming the missing program, not after a wait
    entry = {**runtime.me(), "who": who, "since": host.clock.now(), "command": shlex.join(command)}
    mine = ticket(root, side, entry)
    start = host.clock.now()
    told = -heavy.interval
    try:
        while True:
            ahead = [r for r in queue(root, side) if int(r["ticket"]) < _number(mine)]
            reasons = (
                [f"{len(ahead)} ahead in the {side} queue (first: {ahead[0].get('who')})"]
                if ahead
                else blocked(heavy, host, need)
            )
            if not reasons:
                slots = take(root, side, count, need.slots)
                if slots is not None:
                    break
                holders = running(root, side)
                reasons = [
                    f"no {need.slots} free slot(s) of {count} on side {side}: "
                    + ", ".join(f"{r.get('who')} (pid {r.get('pid')})" for r in holders)
                ]
            waited = host.clock.now() - start
            if waited - told >= heavy.interval:
                told = waited
                say(f"waiting {runtime.age(start, host.clock.now())}: " + "; ".join(reasons))
            host.clock.sleep(min(heavy.interval, 1.0))
    finally:
        mine.unlink(missing_ok=True)
    record = _base(root, side) / "running" / f"{os.getpid()}.json"
    runtime.write(
        record, {**entry, "since": host.clock.now(), "side": side, "slots": slots.numbers}
    )
    return slots, host.clock.now() - start, record


def _number(target: Path) -> int:
    return int(target.stem)
