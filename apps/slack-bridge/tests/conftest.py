"""Shared fixtures: a fully-populated config that needs no environment and no network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from slackbridge import engines
from slackbridge.config import SlackConfig

HUMAN = "U0OPERATOR"
BOT_USER = "U0BRIDGEBOT"


def make_config(**overrides: object) -> SlackConfig:
    """A :class:`SlackConfig` with fake tokens, so nothing reads ``.env`` or the keyring."""
    base: dict[str, object] = {
        "bot_token": "xoxb-test",
        "app_token": "xapp-test",
        "user_token": None,
        "channel_id": "C_TARGET",
        "allowed_user_ids": frozenset({HUMAN}),
        "bot_user_id": BOT_USER,
        "private_user_id": HUMAN,
        "private_email": "operator@example.com",
        "new_session_cwd": Path("/tmp"),
        "new_session_terminal": "auto",
        "watchdog_seconds": 600,
    }
    base.update(overrides)
    return SlackConfig(**base)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _isolated_items_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own items ledger: the default path is the operator's real one."""
    path = tmp_path / "state" / "items.json"
    monkeypatch.setenv("SLACKBRIDGE_ITEMS_FILE", str(path))
    return path


@pytest.fixture(autouse=True)
def _isolated_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Path:
    """No test reads the operator's real ``routes.toml``, no launch grace leaks across, and
    no unit test can start a real Claude session or touch the real tmux: a mutation that
    sent a test down the other worker path once ran the real ``claude --bg``."""
    from claude_sessions import sessions as claude

    from slackbridge import alerts

    if request.node.get_closest_marker("integration") is None:
        monkeypatch.setattr(claude, "CLAUDE_BIN", str(tmp_path / "no-claude-in-unit-tests"))

    monkeypatch.setattr(claude, "SESSION_FILES", tmp_path / "no-session-files")
    monkeypatch.delenv("SLACKBRIDGE_ROUTES_FILE", raising=False)
    # The operator's shell may select a worker model; with AGENT_MODEL set, 13 tests failed
    # on a `--model` they never asked for.
    for name in ("AGENT_BACKEND", "AGENT_MODEL", "AGENT_OLLAMA_BASE_URL", "OLLAMA_CONTEXT_LENGTH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    alerts._launched.clear()

    class _NoTmux:
        def __getattr__(self, name: str) -> object:
            raise OSError("tests never drive the real tmux: replace alerts.tmux_ops")

    monkeypatch.setattr(alerts, "tmux_ops", _NoTmux)
    return tmp_path / "xdg-config" / "slackbridge" / "routes.toml"


@pytest.fixture
def config() -> SlackConfig:
    return make_config()


@pytest.fixture(autouse=True)
def _no_real_tmux(monkeypatch: pytest.MonkeyPatch) -> None:
    """No unit test may start a real tmux session or claude process.

    Measured: a launch path that bypassed the patched runner started a real `claude` in a
    detached tmux session named after a test fixture. Tests that exercise the runners patch
    them again on top of this.
    """
    from terminals import tmux

    def refuse(*args: object, **_: object) -> object:
        raise AssertionError(f"unit test reached real tmux/systemd-run: {args!r}")

    monkeypatch.setattr(tmux, "_tmux", refuse)
    monkeypatch.setattr(tmux, "_run", refuse)


class FakeEngine:
    """An engine that knows at most one session and records what it was asked."""

    def __init__(
        self,
        key: str,
        *,
        sid: str = "",
        pid: int | None = None,
        rows: list[dict[str, Any]] | None = None,
        wake_word: str = "",
        answer: str | None = "hecho",
    ) -> None:
        self.key, self.order, self.wake_word = key, 10, wake_word
        self.sid, self.pid, self._rows, self.answer = sid, pid, rows or [], answer
        self.sent: list[tuple[str, str, str]] = []
        self.acted: list[str] = []

    def resolve(self, sid: str) -> str | None:
        return self.sid if self.sid and self.sid.startswith(sid) else None

    def find_token(self, text: str) -> str | None:
        for token in text.split():
            cleaned = token.strip("`*_<>()[]:.,…")
            if len(cleaned) >= 8 and self.resolve(cleaned):
                return cleaned
        return None

    def last_response(self, sid: str) -> str:
        return "última"

    def live_pid(self, sid: str) -> int | None:
        return self.pid

    def dispatch(
        self, sid: str, instruction: str, *, wait: int, fork: bool = False, suffix: str = ""
    ) -> str:
        self.sent.append((sid, instruction, suffix))
        return f"{self.key}: {instruction}"

    def rows(self, **_: Any) -> list[dict[str, Any]]:
        return self._rows

    def interrupt(self, pid: int) -> tuple[bool, str]:
        self.acted.append(f"interrupt {pid}")
        return True, "ok"

    def close(self, pid: int) -> tuple[bool, str]:
        self.acted.append(f"close {pid}")
        return True, "ok"

    def archive(self, sid: str) -> str:
        return "archivada"

    def start(self, prompt: str, cwd: Path, **_: Any) -> tuple[str | None, str, str | None]:
        self.sent.append(("new", prompt, ""))
        return self.sid or None, "aquí", self.answer

    def healthy(self) -> bool:
        return True


def install(monkeypatch: pytest.MonkeyPatch, *found: FakeEngine) -> None:
    monkeypatch.setattr(engines, "installed", lambda: found)
