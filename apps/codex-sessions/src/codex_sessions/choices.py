"""The models a Codex session in a folder can be given, and the one it gets when nobody says."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from opscore.skills import up_to_repository

from codex_sessions import config
from codex_sessions.runtime import RUNTIME


def default(cwd: Path) -> str:
    """``model`` of the nearest configuration, the project's before the person's; ``""`` when
    none says it and the program chooses."""
    for folder in [*(f / ".codex" for f in up_to_repository(cwd)), config.current().home]:
        try:
            found = tomllib.loads((folder / "config.toml").read_text(encoding="utf-8")).get("model")
        except (OSError, ValueError):
            continue
        if isinstance(found, str) and found.strip():
            return found.strip()
    return ""


def available(cwd: Path) -> dict[str, Any]:
    """``{default, models: [{id, label}]}``; ``id`` is what ``--model`` takes."""
    models = [m for m in RUNTIME.models() if m["available"]]
    return {
        "default": default(cwd),
        "models": [{"id": str(m["id"]), "label": str(m["label"])} for m in models],
    }
