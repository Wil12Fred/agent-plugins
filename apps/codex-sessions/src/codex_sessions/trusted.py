"""The folders the person told Codex to trust, from its own configuration."""

from __future__ import annotations

import tomllib
from pathlib import Path

from codex_sessions import config


def folders() -> list[str]:
    try:
        kept = tomllib.loads((config.current().home / "config.toml").read_text(encoding="utf-8"))
        return [
            path
            for path, project in (kept.get("projects") or {}).items()
            if isinstance(project, dict)
            and project.get("trust_level") == "trusted"
            and Path(path).is_dir()
        ]
    except (OSError, ValueError, AttributeError):
        return []
