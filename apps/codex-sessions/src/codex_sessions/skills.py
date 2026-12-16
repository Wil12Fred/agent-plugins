"""The skills a person can call by name in a Codex session started in a folder: the person's own,
the ones that ship with Codex, the project's, and those of the plugins switched on."""

from __future__ import annotations

import tomllib
from pathlib import Path

from opscore import skills

from codex_sessions import config


def _plugins(home: Path) -> list[tuple[str, Path]]:
    """``(name, folder)`` of each plugin that is on; the newest copy kept of it."""
    try:
        kept = tomllib.loads((home / "config.toml").read_text(encoding="utf-8")).get("plugins")
    except (OSError, ValueError):
        return []
    found = []
    for key, chosen in (kept if isinstance(kept, dict) else {}).items():
        name, _, market = str(key).partition("@")
        if not isinstance(chosen, dict) or chosen.get("enabled") is False:
            continue
        copies = sorted(
            (home / "plugins" / "cache" / market / name).glob("*/skills"),
            key=lambda p: p.stat().st_mtime,
        )
        if copies:
            found.append((name, copies[-1]))
    return found


def available(cwd: Path) -> list[dict[str, str]]:
    """``{name, description, call}``, by name; ``call`` is what is typed to use it."""
    home = config.current().home
    folders = [home / "skills" / ".system", home / "skills", Path.home() / ".agents" / "skills"]
    folders += [f / ".agents" / "skills" for f in reversed(skills.up_to_repository(cwd))]
    found = {
        skill.name: skill.description
        for folder in folders
        for skill in skills.in_folder(folder)
        if skill.by_person
    }
    for plugin, folder in _plugins(home):
        found |= {f"{plugin}:{s.name}": s.description for s in skills.in_folder(folder)}
    return [
        {"name": name, "description": found[name], "call": f"${name}"} for name in sorted(found)
    ]
