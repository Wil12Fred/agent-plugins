"""Which session opened which: what an agent starts is told from what a person does.

Only a session started through this program is noted, when the process that asks runs inside
another. One an agent starts with the engine's own command is not: nothing says whose it is.
"""

from __future__ import annotations

import json
from pathlib import Path

FILE = "openers.jsonl"


def path(state_file: Path) -> Path:
    return state_file.parent / FILE


def read(state_file: Path) -> dict[str, str]:
    """``{session: the one that opened it}``. A line that cannot be read is skipped."""
    found: dict[str, str] = {}
    try:
        lines = path(state_file).read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            one = json.loads(line)
            found[str(one["sid"])] = str(one["by"])
        except (ValueError, KeyError, TypeError):
            continue
    return found


def note(state_file: Path, sid: str, by: str) -> None:
    """One line at the end, so that two sessions started at once both stay. The session is
    already open: a disk that refuses loses the note, never the answer."""
    where = path(state_file)
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        with where.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"sid": sid, "by": by}) + "\n")
    except OSError:
        return
