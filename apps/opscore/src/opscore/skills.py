"""Agent skills on disk: a folder with a ``SKILL.md`` whose first lines say what it is for."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

_HEADER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_KEY = re.compile(r"^([A-Za-z][\w-]*):[ \t]*(.*)$")
MOST_READ = 20_000
"""Characters read of a file: its header is at the top."""


@dataclass(frozen=True)
class Skill:
    name: str
    """The folder's name, which is what it is called by."""
    description: str
    path: Path
    by_person: bool = True
    """False when only the agent may start it (``user-invocable: false``)."""


def header(text: str) -> dict[str, str]:
    """The first-level keys of a Markdown file's header; a value over several lines is joined."""
    found = _HEADER.match(text.replace("\r\n", "\n"))
    keys: dict[str, str] = {}
    last = ""
    for line in found[1].splitlines() if found else []:
        one = _KEY.match(line)
        if one:
            last = one[1].lower()
            keys[last] = "" if one[2] in (">", "|", ">-", "|-", ">+", "|+") else one[2].strip()
        elif last and line.startswith((" ", "\t")):
            keys[last] = f"{keys[last]} {line.strip()}".strip()
        elif line.strip():
            last = ""
    return {key: _unquoted(value) for key, value in keys.items()}


def _unquoted(value: str) -> str:
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


def in_folder(folder: Path) -> Iterator[Skill]:
    """The skills right under ``folder``, by name; one that cannot be read is left out."""
    try:
        files = sorted(folder.glob("*/SKILL.md"))
    except OSError:
        return
    for file in files:
        try:
            with file.open(encoding="utf-8", errors="replace") as opened:
                keys = header(opened.read(MOST_READ))
        except OSError:
            continue
        yield Skill(
            file.parent.name,
            keys.get("description", ""),
            file,
            keys.get("user-invocable", "").lower() != "false",
        )


def up_to_repository(cwd: Path) -> list[Path]:
    """``cwd`` and the folders over it up to its repository's; ``cwd`` alone outside one."""
    over = [cwd, *cwd.parents]
    root = next((i for i, folder in enumerate(over) if (folder / ".git").exists()), 0)
    return over[: root + 1]
