"""The programs this package shells out to, and what stops working without each."""

from __future__ import annotations

import shutil
from typing import Any

from claude_sessions import archive, config, paths


def check() -> list[dict[str, Any]]:
    """Rows with program, level (``required``: refuse, ``degraded``: warn), satisfied,
    purpose and install."""

    def row(
        program: str, names: tuple[str, ...], level: str, purpose: str, install: str
    ) -> dict[str, Any]:
        return {
            "program": program,
            "level": level,
            "satisfied": any(shutil.which(name) for name in names),
            "purpose": purpose,
            "install": install,
        }

    return [
        row(
            "claude",
            (paths.CLAUDE_BIN,),
            "required",
            "there is no Claude Code to drive",
            "install Claude Code (https://claude.com/claude-code), "
            "or point CLAUDE_SESSIONS_CLAUDE_BINARY at an existing one",
        ),
        row(
            "tmux",
            ("tmux",),
            "required",
            "typing a reply into a session that is already running, and tmux workers",
            "apt install tmux · pacman -S tmux · brew install tmux",
        ),
        row(
            "qdbus",
            # `qdbus6` on newer Plasma, `qdbus` before it: either is enough.
            ("qdbus6", "qdbus"),
            "degraded",
            "finding sessions running in a KDE terminal window. Without it only "
            "sessions inside tmux are discoverable",
            "part of Plasma: apt install qdbus-qt6 · pacman -S qt6-tools",
        ),
        {
            **row(
                "node",
                (config.get("node_binary"),),
                "degraded",
                "archiving, bringing back and deleting a session",
                f"Node 18 or later, and the vendor's SDK: {archive.INSTALL}",
            ),
            "satisfied": archive.installed(),
        },
    ]
