"""No test reads the operator's Claude state, nor can reach a real tmux or claude.

Measured elsewhere: a launch path that bypassed the patched runner started a real `claude`
in a detached tmux session named after a test fixture.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

SID = "11111111-2222-3333-4444-555555555555"
PID = 4321
NAME = "support-worker"


@pytest.fixture(autouse=True)
def _isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    for name in list(os.environ):
        prefixes = ("CLAUDE", "AGENT_", "SLACK", "OLLAMA_", "ANTHROPIC_", "NEW_SESSION")
        if name.startswith(prefixes):
            monkeypatch.delenv(name)
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(tmp_path / "none.env"))
    if request.node.get_closest_marker("integration") is not None:
        return
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for kind in ("CONFIG", "STATE"):
        monkeypatch.setenv(f"XDG_{kind}_HOME", str(tmp_path / f"xdg-{kind.lower()}"))
    monkeypatch.setenv("CLAUDE_SESSIONS_CLAUDE_BINARY", str(tmp_path / "no-claude-in-unit-tests"))
    monkeypatch.setenv("CLAUDE_SESSIONS_DISCOVERY_WAIT", "0")

    from terminals import tmux

    from claude_sessions import runtime

    def refuse(*args: object, **_: object) -> object:
        raise AssertionError(f"unit test reached real tmux/systemd-run: {args!r}")

    monkeypatch.setattr(tmux, "_tmux", refuse)
    monkeypatch.setattr(tmux, "_run", refuse)
    monkeypatch.setattr(tmux, "find_pane", lambda family: None)

    class _NoTmux:
        def __getattr__(self, name: str) -> object:
            raise AssertionError("tests never drive the real tmux: replace runtime.tmux_ops")

    monkeypatch.setattr(runtime, "tmux_ops", _NoTmux)


class FakeTmux:
    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.launched: list[tuple[str, str, list[str]]] = []
        self.killed: list[str] = []
        self.launch_ok = True

    def exists(self, name: str) -> bool:
        return name in self.sessions

    def pane_pid(self, name: str) -> int | None:
        return self.sessions[name]["pid"] if name in self.sessions else None

    def capture(self, name: str) -> str:
        return "\n".join(["❯ ", "─" * 20, self.sessions[name]["footer"]])

    def kill(self, name: str) -> bool:
        self.killed.append(name)
        return self.sessions.pop(name, None) is not None

    def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
        self.launched.append((name, cwd, argv))
        return (True, "") if self.launch_ok else (False, "duplicate session")

    def global_env(self) -> dict[str, str] | None:
        return {}
