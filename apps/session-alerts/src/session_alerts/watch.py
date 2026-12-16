"""Who waits for a person, and whether that was told: each wait is told once.

A wait is a session and the moment it began, so a second prompt of the same session is news and
the same one, however often it is read, is not. What was told is kept in a file: a restart of the
service does not tell it again.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from notifiers import Notifier

from session_alerts import words

APART = 3
"""More that this waiting at once are told in one push, which opens none of them."""


class Unread(Exception):
    """The sessions could not be listed: nothing is known, which is not "nobody waits"."""


@dataclass(frozen=True)
class Wait:
    sid: str
    name: str
    kind: str
    since: str

    @property
    def key(self) -> str:
        return f"{self.sid}@{self.since}"


def waits(rows: list[dict[str, Any]]) -> list[Wait]:
    """One without a name is called by its folder and the start of its id: its title may be what
    somebody asked."""
    found = []
    for row in rows:
        needs = row.get("needs")
        if not isinstance(needs, dict):
            continue
        sid = str(row.get("sid") or "")
        folder = Path(str(row.get("project") or "")).name or "session"
        name = str(row.get("name") or "") or f"{folder} {sid[:8]}"
        found.append(Wait(sid, name, str(needs.get("kind") or ""), str(needs.get("since") or "")))
    return found


@dataclass
class Told:
    """The waits already told, on disk."""

    path: Path
    keys: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        try:
            self.keys = {str(k) for k in json.loads(self.path.read_text(encoding="utf-8"))}
        except (OSError, ValueError, TypeError):
            self.keys = set()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.path.with_suffix(".new")
        fresh.write_text(json.dumps(sorted(self.keys)), encoding="utf-8")
        os.replace(fresh, self.path)


@dataclass
class Alerts:
    read: Callable[[], list[dict[str, Any]]]
    place: Notifier
    told: Told
    say: Callable[[str], None]
    clock: Callable[[], float]
    settle: float = 20.0
    language: str = "en"
    link: str = ""
    _seen: dict[str, float] = field(default_factory=dict)
    _trouble: str = ""

    def look(self) -> None:
        """One look: tell what has waited long enough and was not told. What cannot be sent is
        tried again at the next look, and only while it is still needed."""
        try:
            now = waits(self.read())
        except Unread as why:
            return self._troubled(f"the sessions were not read: {why}")
        at = self.clock()
        keys = {w.key for w in now}
        self._seen = {w.key: self._seen.get(w.key, at) for w in now}
        if not self.told.keys <= keys:
            self.told.keys &= keys
            self.told.save()
        due = [
            w for w in now if w.key not in self.told.keys and at - self._seen[w.key] >= self.settle
        ]
        if not due:
            return self._troubled("")
        if len(due) > (APART if self.link else 1):
            return self._tell(due, words.many([w.name for w in due], self.language), "")
        for one in due:
            text = words.one(one.name, one.kind, self.language)
            self._tell([one], text, self._link(one))

    def _link(self, one: Wait) -> str:
        if not self.link:
            return ""
        need = words.slug(words.need(one.kind, self.language))
        parts = {"{name}": words.slug(one.name), "{need}": need, "{sid}": one.sid}
        link = self.link
        for mark, value in parts.items():
            link = link.replace(mark, value)
        return link

    def _tell(self, due: list[Wait], text: str, link: str) -> None:
        if why := self.place.send(text, link):
            return self._troubled(f"not sent: {why}")
        self.told.keys |= {w.key for w in due}
        self.told.save()
        self._trouble = ""
        self.say(f"told: {text}")

    def _troubled(self, why: str) -> None:
        """Said when it begins and when it changes, not at every look."""
        if why and why != self._trouble:
            self.say(why)
        self._trouble = why
