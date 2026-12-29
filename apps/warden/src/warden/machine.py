"""What warden asks of the machine, behind ports a test replaces.

``Runner`` runs a program to completion and sends an HTTP GET; ``Metrics`` reads load, memory,
free space and GPU memory; ``Clock`` tells the time and sleeps. Nothing else in warden starts a
program it waits for, reads ``/proc`` for limits or sleeps.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from opscore.errors import ConfigError


@dataclass(frozen=True)
class Done:
    returncode: int
    stdout: str = ""
    stderr: str = ""

    def tail(self, lines: int = 20) -> list[str]:
        return (self.stdout + self.stderr).strip().splitlines()[-lines:]


class Runner(Protocol):
    def run(self, argv: Sequence[str], *, cwd: str | None = None, timeout: float = 120) -> Done:
        """Run ``argv`` to completion. A program that cannot be started answers 127."""
        ...

    def get(self, url: str, *, timeout: float = 5) -> tuple[int, str] | None:
        """``(status, body)`` of a GET, or ``None`` when nothing answered."""
        ...


class Metrics(Protocol):
    def load1(self) -> float: ...
    def mem_available_gb(self) -> float: ...
    def free_gb(self, path: str) -> float: ...
    def gpu_free_gb(self) -> float:
        """The most memory free on any one GPU. Raises ConfigError when it cannot be read."""
        ...


class Clock(Protocol):
    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


class RealRunner:
    def run(self, argv: Sequence[str], *, cwd: str | None = None, timeout: float = 120) -> Done:
        try:
            done = subprocess.run(
                list(argv),
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                stdin=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            return Done(127, "", f"{argv[0]}: not found")
        except subprocess.TimeoutExpired:
            return Done(124, "", f"{argv[0]}: still running after {timeout:g} s")
        except OSError as exc:
            return Done(126, "", f"{argv[0]}: {exc}")
        return Done(done.returncode, done.stdout, done.stderr)

    def get(self, url: str, *, timeout: float = 5) -> tuple[int, str] | None:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as answer:  # noqa: S310
                return int(answer.status), answer.read(65536).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return int(exc.code), ""
        except (OSError, ValueError):
            return None


GIB = 1024**3


class RealMetrics:
    def load1(self) -> float:
        with open("/proc/loadavg") as f:
            return float(f.read().split()[0])

    def mem_available_gb(self) -> float:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024 / GIB
        raise ConfigError("/proc/meminfo has no MemAvailable line: this kernel is too old")

    def free_gb(self, path: str) -> float:
        found = os.statvfs(path)
        return found.f_bavail * found.f_frsize / GIB

    def gpu_free_gb(self) -> float:
        program = shutil.which("nvidia-smi")
        if program is None:
            raise ConfigError(
                "nvidia-smi is not installed: free GPU memory cannot be read on this machine",
                detail="leave out --gpu-mem-gb, or install the GPU's driver tools",
            )
        done = RealRunner().run(
            [program, "--query-gpu=memory.free", "--format=csv,noheader,nounits"], timeout=15
        )
        try:
            free_mib = [float(line) for line in done.stdout.split() if line.strip()]
        except ValueError:
            free_mib = []
        if done.returncode != 0 or not free_mib:
            raise ConfigError(
                f"nvidia-smi answered no free memory (exit {done.returncode})",
                detail="\n".join(done.tail(5)),
            )
        return max(free_mib) / 1024


class RealClock:
    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


@dataclass
class Host:
    """Everything warden asks of the machine."""

    runner: Runner = field(default_factory=RealRunner)
    metrics: Metrics = field(default_factory=RealMetrics)
    clock: Clock = field(default_factory=RealClock)


def _die_with_parent() -> Callable[[], None] | None:
    """A ``preexec_fn`` that has the kernel send SIGTERM to the child when warden dies.

    Without it, a warden killed with SIGKILL releases its lease (the kernel closes the lock)
    while the command it guarded runs on, unguarded."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
    except OSError:
        return None
    prctl = libc.prctl

    def preexec() -> None:
        prctl(1, int(signal.SIGTERM), 0, 0, 0)  # PR_SET_PDEATHSIG

    return preexec


def spawn(argv: Sequence[str], *, stdout_to_stderr: bool = False) -> int:
    """Run ``argv`` in the foreground, its exit code returned (128+N for a signal).

    SIGINT and SIGTERM sent to warden reach the command; the command dies if warden does."""
    import sys

    try:
        child = subprocess.Popen(
            list(argv),
            preexec_fn=_die_with_parent(),  # noqa: PLW1509 - one call, no threads yet
            stdout=sys.stderr if stdout_to_stderr else None,
        )
    except FileNotFoundError:
        raise ConfigError(f"{argv[0]}: no such program") from None

    def forward(signum: int, _frame: object) -> None:
        child.send_signal(signum)

    previous = {s: signal.signal(s, forward) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        while True:
            try:
                code = child.wait()
                break
            except KeyboardInterrupt:  # the terminal sent SIGINT to the child as well
                continue
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)
    return 128 - code if code < 0 else code
