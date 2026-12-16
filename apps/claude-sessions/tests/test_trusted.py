"""Only the folders Claude Code was told to trust, and that are still there."""

from __future__ import annotations

import json
from pathlib import Path

from claude_sessions import trusted


def test_only_what_was_trusted_and_exists(tmp_path: Path) -> None:
    yes, no = tmp_path / "yes", tmp_path / "no"
    yes.mkdir()
    no.mkdir()
    assert trusted.folders() == []  # nothing to read yet
    state = trusted._state()
    state.parent.mkdir(parents=True, exist_ok=True)
    told = {"hasTrustDialogAccepted": True}
    projects = {
        str(yes): told,
        str(no): {"hasTrustDialogAccepted": False},
        str(tmp_path / "x"): told,
    }
    state.write_text(json.dumps({"projects": projects}))
    assert trusted.folders() == [str(yes)]
    state.write_text("broken")
    assert trusted.folders() == []
