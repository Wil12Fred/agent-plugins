"""Where a worker supervised from here keeps its record, and one hand-over at a time."""

from __future__ import annotations

import fcntl
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from opscore.errors import ValidationError

from claude_sessions import config
from claude_sessions.runtime import Outcome


class WorkerState:
    """``{"workers": {name: record}, "launched": {name: epoch}}``."""

    def __init__(self, path: Path) -> None:
        self.path = path
        data: Any = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            # An unreadable record read as "none" would make every worker look foreign.
            raise ValidationError(f"workers state {path}: {exc}") from None
        if not isinstance(data, dict):
            raise ValidationError(f"workers state {path}: expected a JSON object")
        self._workers: dict[str, dict[str, Any]] = dict(data.get("workers") or {})
        self._launched: dict[str, float] = dict(data.get("launched") or {})

    def record(self, name: str) -> dict[str, Any]:
        return dict(self._workers.get(name) or {})

    def records(self) -> dict[str, dict[str, Any]]:
        return {name: dict(record) for name, record in self._workers.items()}

    def recent(self, name: str) -> bool:
        age = time.time() - float(self._launched.get(name) or 0)
        return 0 <= age < float(config.get("launch_grace"))

    def store(self, name: str, outcome: Outcome) -> None:
        if outcome.record is None and not outcome.launched:
            return
        if outcome.record is not None:
            self._workers[name] = dict(outcome.record)
        if outcome.launched:
            self._launched[name] = time.time()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps({"workers": self._workers, "launched": self._launched}))
        os.replace(tmp, self.path)


@contextmanager
def locked(path: Path) -> Iterator[WorkerState]:
    """The state, held exclusively: two commands together must not start two workers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(path.suffix + ".lock"), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield WorkerState(path)
