"""Tokens, kept until shortly before the 24 hours the documentation gives them.

One per API, partner key and place key: a token answers for one place, so mixing two would
read or cancel another gym's bookings. Keys are stored as a digest, never as they are.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LIFETIME = 24 * 3600


def key(base_url: str, partner: str, place: str) -> str:
    return hashlib.sha256(json.dumps([base_url, partner, place]).encode()).hexdigest()


@dataclass
class Tokens:
    """A store in memory and, when ``file`` is given, on disk."""

    file: Path | None = None
    margin: int = 300
    now: Callable[[], float] = time.time
    _memory: dict[str, dict[str, Any]] = field(default_factory=dict, repr=False)

    def get(self, name: str) -> str | None:
        """The token, unless it is near its end. An unreadable entry is no token."""
        found = self._memory.get(name) or self._read().get(name)
        if not isinstance(found, dict):
            return None
        value, since = found.get("token"), found.get("obtained")
        if not isinstance(value, str) or not value or not isinstance(since, int | float):
            return None
        age = self.now() - since
        return value if 0 <= age < LIFETIME - self.margin else None

    def put(self, name: str, token: str) -> None:
        self._memory[name] = {"token": token, "obtained": int(self.now())}
        self._write({**self._read(), name: self._memory[name]})

    def drop(self, name: str) -> None:
        self._memory.pop(name, None)
        data = self._read()
        if data.pop(name, None) is not None:
            self._write(data)

    def _read(self) -> dict[str, Any]:
        if self.file is None:
            return {}
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict[str, Any]) -> None:
        if self.file is None:
            return
        self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # A temporary file is created 0600 and replaces the old one whole.
        handle, name = tempfile.mkstemp(dir=self.file.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(data, out)
            os.replace(name, self.file)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name)
            raise
