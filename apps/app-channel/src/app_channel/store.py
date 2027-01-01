"""What the channel remembers per key of one profile: its state, its times, its record.

One JSON file per profile (``<state_dir>/<profile>/sessions.json``), written whole and moved
into place. It holds no text: the conversation is the engine's, or the application's. A key
that never wrote has no entry. ``<state_dir>/<profile>/keys/<key>/`` is from when an engine
could write here: it is only removed, with its key.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

NONE, LIVE, DORMANT = "none", "live", "dormant"
VERSION = 1


@dataclass(frozen=True)
class Entry:
    """One key's session."""

    key: str
    state: str = LIVE
    last_message_at: float = 0.0
    last_seen_at: float = 0.0
    """The last time its owner was seen: a message, or presence saying online."""
    online: bool = True
    """What presence said last; the channel never guesses it."""
    reason: str = ""
    """Why it was dormant: ``offline``, ``idle`` or ``evicted``."""
    record: Mapping[str, Any] = field(default_factory=dict)
    """The engine's own: what it needs to carry the conversation on."""
    model: str = ""
    """The ``engine:model`` its current transcript runs on, or its next new one will;
    ``""``: the profile's default (an entry written before models were recorded)."""
    current: str = ""
    """The current transcript's id (a ``start.session_id``); ``""``: none, or not known."""
    transcripts: Mapping[str, str] = field(default_factory=dict)
    """Every transcript the key has had, by id: the model it runs on."""
    records: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """By model: that engine's record, kept while a transcript of another model is current."""
    effort: str = ""
    """How long its model is told to think, as the last message said (``""``: the model's own)."""

    def dormant(self, reason: str) -> Entry:
        return replace(self, state=DORMANT, reason=reason)


class Store:
    """The entries of one profile, on disk. Not locked: its caller holds the profile's lock."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.file = folder / "sessions.json"
        self._entries: dict[str, Entry] = {}
        self._read()

    def _read(self) -> None:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            raise OSError(f"{self.file} cannot be read: {exc}") from exc
        for key, raw in (data.get("keys") or {}).items():
            if isinstance(raw, dict):
                known = {k: v for k, v in raw.items() if k in Entry.__dataclass_fields__}
                self._entries[key] = Entry(**{**known, "key": key})

    def get(self, key: str) -> Entry | None:
        return self._entries.get(key)

    def __iter__(self) -> Iterator[Entry]:
        return iter(sorted(self._entries.values(), key=lambda e: e.key))

    def put(self, entry: Entry) -> None:
        self._entries[entry.key] = entry
        self._write()

    def drop(self, key: str) -> bool:
        """Forget ``key``: its entry and its directory. ``False`` when there was neither."""
        had = self._entries.pop(key, None) is not None
        home = self.home(key)
        if home.exists():
            shutil.rmtree(home)
            had = True
        if had:
            self._write()
        return had

    def home(self, key: str) -> Path:
        return self.folder / "keys" / key

    def _write(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        body = {
            "version": VERSION,
            "keys": {e.key: {k: v for k, v in asdict(e).items() if k != "key"} for e in self},
        }
        fd, temporary = tempfile.mkstemp(dir=self.folder, prefix=".sessions.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(body, handle, ensure_ascii=False, indent=1, sort_keys=True)
            os.replace(temporary, self.file)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
