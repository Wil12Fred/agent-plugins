"""Every external program runs through here, with a timeout.

adb waits forever on a stale wireless connection, and a monitor that hangs reports nothing,
which reads exactly like "nothing changed". So no call is made without a limit, and the
runner is a parameter everywhere, which is how the tests replace it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from opscore.errors import ConfigError

TIMED_OUT = 124
MISSING = 127


@dataclass(frozen=True)
class Result:
    code: int
    out: bytes = field(default=b"", repr=False)

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def text(self) -> str:
        return self.out.decode("utf-8", "replace").replace("\r", "")


Run = Callable[[Sequence[str], float], Result]
"""``run(argv, timeout_seconds) -> Result``. Never raises for a failing program."""


def run(argv: Sequence[str], timeout: float, env: Mapping[str, str] | None = None) -> Result:
    """The real runner: stdout only, stderr discarded, ``124`` on timeout, ``127`` if missing."""
    try:
        done = subprocess.run(
            list(argv),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            env=None if env is None else {**os.environ, **env},
        )
    except subprocess.TimeoutExpired:
        return Result(TIMED_OUT)
    except (FileNotFoundError, PermissionError):
        return Result(MISSING)
    return Result(done.returncode, done.stdout)


def locate(program: str, variable: str) -> str:
    """``program`` as a runnable path, or a refusal naming the variable that fixes it."""
    found = shutil.which(program)
    if found:
        return found
    raise ConfigError(
        f"{program}: not found or not executable",
        detail=f"install it, or set {variable} to its path",
    )
