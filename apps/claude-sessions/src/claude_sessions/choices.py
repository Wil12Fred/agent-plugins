"""The models a session in a folder can be given, and the one it gets when nobody says."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from opscore.skills import up_to_repository

from claude_sessions import config, paths
from claude_sessions.runtime import RUNTIME
from claude_sessions.switch import efforts_of


def default(cwd: Path) -> str:
    """The model of a session started in ``cwd``, as Claude Code's settings name it, the nearest
    one first; ``""`` when none does and the program follows the account."""
    return str(config.get("model") or "").strip() or _setting(cwd, "model")


def _setting(cwd: Path, key: str) -> str:
    near = [f / ".claude" / n for f in up_to_repository(cwd) for n in _FILES]
    for file in [*near, paths.CLAUDE_HOME / "settings.json"]:
        try:
            found: Any = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        chosen = found.get(key) if isinstance(found, dict) else None
        if isinstance(chosen, str) and chosen.strip():
            return chosen.strip()
    return ""


_FILES = ("settings.local.json", "settings.json")


def local() -> list[str]:
    """The models Ollama has on this machine that Claude Code is run on here; none when it does
    not answer at once."""
    url = str(config.get("ollama_url")).strip().rstrip("/")
    try:
        with urlopen(f"{url}/api/tags", timeout=1) as response:  # noqa: S310 - configured local URL
            found = json.load(response)
    except (OSError, ValueError):
        return []
    names = [m.get("name") for m in found.get("models") or [] if isinstance(m, dict)]
    return [str(n) for n in names if str(n or "").lower().startswith("qwen")]


def available(cwd: Path) -> dict[str, Any]:
    """``{default, default_effort, models: [{id, label, efforts?}]}``; ``id`` is what
    ``--model`` takes."""
    vendor = [
        {"id": str(m["id"]), "label": str(m["label"]), "efforts": list(efforts_of(str(m["id"])))}
        for m in RUNTIME.models()
        if m["available"]
    ]
    return {
        "default": default(cwd),
        "default_effort": _setting(cwd, "effortLevel"),
        "models": [*vendor, *({"id": n, "label": f"{n} (local GPU)"} for n in local())],
    }
