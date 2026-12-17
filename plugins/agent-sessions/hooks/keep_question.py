#!/usr/bin/env python3
"""Keep the questions a session is asking, so that a person can answer them from somewhere else.

Claude Code holds a pending ``AskUserQuestion`` in memory and writes it to the transcript only when
something else happens in the session (measured on 2.1.351: nothing was written for 50 seconds).
This hook is told of it just before it is shown. It keeps the call in
``$XDG_STATE_HOME/claude-sessions/forms/<session>.json``, which only its owner may read and where
the ``claude-sessions`` package looks, and removes it once it was answered.

It decides nothing and prints nothing: the question is asked the same with or without it.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

SESSION = re.compile(r"[\w-]{8,64}")


def folder() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    state = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"
    return state / "claude-sessions" / "forms"


def keep(payload: dict[str, Any]) -> None:
    session = payload.get("session_id")
    if payload.get("tool_name") != "AskUserQuestion" or not isinstance(session, str):
        return
    if not SESSION.fullmatch(session):
        return
    file = folder() / f"{session}.json"
    if payload.get("hook_event_name") != "PreToolUse":
        file.unlink(missing_ok=True)
        return
    file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    call = {"id": payload.get("tool_use_id"), "input": payload.get("tool_input")}
    handle, name = tempfile.mkstemp(dir=file.parent, prefix=".form-")  # mode 0600
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump(call, out)
    os.replace(name, file)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        if isinstance(payload, dict):
            keep(payload)
    except (OSError, ValueError):
        return  # the question must be asked anyway


if __name__ == "__main__":
    main()
