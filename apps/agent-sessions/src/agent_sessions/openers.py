"""Which session a worker started by name had, kept once the worker is archived."""

from __future__ import annotations

import json
from pathlib import Path

ENDED = "ended.jsonl"


def path(state_file: Path, file: str = ENDED) -> Path:
    return state_file.parent / file


def read(state_file: Path, file: str = ENDED) -> dict[str, str]:
    """``{session: the worker it was}``. A line that cannot be read is skipped."""
    found: dict[str, str] = {}
    try:
        lines = path(state_file, file).read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            one = json.loads(line)
            found[str(one["sid"])] = str(one["by"])
        except (ValueError, KeyError, TypeError):
            continue
    return found


def note(state_file: Path, sid: str, by: str, file: str = ENDED) -> None:
    """One line at the end, so that two sessions started at once both stay. The session is
    already open: a disk that refuses loses the note, never the answer."""
    where = path(state_file, file)
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        with where.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"sid": sid, "by": by}) + "\n")
    except OSError:
        return
