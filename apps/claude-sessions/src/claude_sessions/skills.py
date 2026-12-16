"""The skills a person can call by name in a Claude Code session started in a folder.

Read from where Claude Code reads them: the person's own, the project's, and those of the
plugins switched on there, which are called ``plugin:skill``. The ones that ship inside the
program are not files, so they are not here."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from opscore import skills

from claude_sessions import paths


def _read(path: Path) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _plugins(cwd: Path) -> list[tuple[str, Path]]:
    """``(name, folder)`` of each plugin on in ``cwd``: the nearest setting wins."""
    on: dict[str, Any] = {}
    over = reversed(skills.up_to_repository(cwd))
    project = [
        f / ".claude" / name for f in over for name in ("settings.json", "settings.local.json")
    ]
    for file in [paths.CLAUDE_HOME / "settings.json", *project]:
        chosen = _read(file).get("enabledPlugins")
        on.update(chosen if isinstance(chosen, dict) else {})
    installed = _read(paths.CLAUDE_HOME / "plugins" / "installed_plugins.json").get("plugins")
    found = []
    for key, copies in (installed if isinstance(installed, dict) else {}).items():
        if on.get(key) is not True or not isinstance(copies, list):
            continue
        usable = [
            c
            for c in copies
            if isinstance(c, dict)
            and c.get("installPath")
            and (not c.get("projectPath") or cwd.is_relative_to(str(c["projectPath"])))
        ]
        if usable:
            found.append((str(key).partition("@")[0], Path(str(usable[-1]["installPath"]))))
    return found


def available(cwd: Path) -> list[dict[str, str]]:
    """``{name, description, call}``, by name; ``call`` is what is typed to use it."""
    found: dict[str, str] = {}
    for folder in [paths.CLAUDE_HOME, *(f / ".claude" for f in skills.up_to_repository(cwd))]:
        for skill in skills.in_folder(folder / "skills"):
            if skill.by_person:
                found[skill.name] = skill.description
    for plugin, folder in _plugins(cwd):
        for skill in skills.in_folder(folder / "skills"):
            if skill.by_person:
                found[f"{plugin}:{skill.name}"] = skill.description
    return [
        {"name": name, "description": found[name], "call": f"/{name}"} for name in sorted(found)
    ]
