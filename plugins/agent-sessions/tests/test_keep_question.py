"""The question a session asks is kept while it is open, and only then."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

PLUGIN = Path(__file__).parents[1]
HOOK = PLUGIN / "hooks" / "keep_question.py"
SID = "aaaaaaaa-1111-2222-3333-444444444444"


def run(state: Path, given: str) -> Path:
    done = subprocess.run(
        [sys.executable, str(HOOK)],
        input=given,
        capture_output=True,
        text=True,
        env={**os.environ, "XDG_STATE_HOME": str(state)},
        check=True,
    )
    assert done.stdout == ""  # anything printed could be taken as a decision
    return state / "claude-sessions" / "forms"


def event(name: str, **more: Any) -> str:
    asked = {"questions": [{"question": "Go?"}]}
    base = {"tool_name": "AskUserQuestion", "tool_use_id": "t1", "tool_input": asked}
    return json.dumps({**base, "session_id": SID, "hook_event_name": name, **more})


def test_it_is_kept_for_its_owner_alone_and_removed_when_answered(tmp_path: Path) -> None:
    file = run(tmp_path, event("PreToolUse")) / f"{SID}.json"
    assert json.loads(file.read_text()) == {
        "id": "t1",
        "input": {"questions": [{"question": "Go?"}]},
    }
    assert file.stat().st_mode & 0o077 == 0 and file.parent.stat().st_mode & 0o077 == 0
    run(tmp_path, event("PostToolUse"))
    assert list(file.parent.iterdir()) == []


def test_what_is_not_a_question_or_cannot_be_read_is_left_alone(tmp_path: Path) -> None:
    """Rule: a hook that fails must not stop the question, and an id never becomes a path."""
    for given in (
        "{",
        "[]",
        event("PreToolUse", tool_name="Bash"),
        event("PreToolUse", session_id="../../../x"),
    ):
        assert not run(tmp_path, given).exists()


def test_the_hook_is_where_the_other_engine_does_not_look() -> None:
    """Rule: an engine that finds `hooks/hooks.json` would ask every person to trust a hook that
    does nothing there. Only the manifest of the engine that has the tool names it."""
    assert not (PLUGIN / "hooks" / "hooks.json").exists()
    named = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["hooks"]
    assert (PLUGIN / named).is_file()
    assert "hooks" not in json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text())
