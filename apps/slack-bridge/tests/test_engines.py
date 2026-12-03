"""Engines are plugins: found by entry point, never named by the gateway."""

from __future__ import annotations

import logging
import re
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest
from conftest import HUMAN, FakeEngine, install, make_config

from slackbridge import engines, ui

APPS = Path(__file__).resolve().parents[2]


class Point:
    def __init__(self, name: str, found: Any) -> None:
        self.name, self.found = name, found

    def load(self) -> Any:
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


def test_a_plugin_that_does_not_load_is_reported_and_the_rest_work(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule: one broken engine must not take the gateway down, nor vanish silently."""
    late, early = FakeEngine("late"), FakeEngine("early")
    late.order, early.order = 20, 10
    points = [Point("late", late), Point("bad", ImportError("boom")), Point("early", early)]
    with caplog.at_level(logging.ERROR):
        found = engines.load(points)  # type: ignore[arg-type]
    assert [e.key for e in found] == ["early", "late"]
    assert "'bad'" in caplog.text and "boom" in caplog.text


def test_both_engines_are_installed_and_satisfy_the_port() -> None:
    """Contract: every method of the port exists on every installed plugin."""
    found = engines.load(list(entry_points(group=engines.GROUP)))
    assert [e.key for e in found] == ["claude", "codex"]
    wanted = {n for n in vars(engines.Engine) if not n.startswith("_")}
    wanted |= set(engines.Engine.__annotations__)
    for engine in found:
        assert not [n for n in wanted if not hasattr(engine, n)], engine.key


def test_without_any_engine_nothing_is_started(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch)
    assert engines.for_prompt("hola") is None and engines.owner("abc12345") is None


@pytest.mark.parametrize(
    ("prompt", "key", "body"),
    [
        ("Codex revisa esto", "codex", "revisa esto"),
        ("codex: revisa", "codex", "revisa"),
        ("codex", "claude", "codex"),
        ("revisa esto", "claude", "revisa esto"),
    ],
)
def test_the_first_word_chooses_the_engine(
    monkeypatch: pytest.MonkeyPatch, prompt: str, key: str, body: str
) -> None:
    install(monkeypatch, FakeEngine("claude"), FakeEngine("codex", wake_word="codex"))
    chosen = engines.for_prompt(prompt)
    assert chosen is not None and (chosen[0].key, chosen[1]) == (key, body)


class Slack:
    def __init__(self) -> None:
        self.posts: list[str] = []
        self.updates: list[str] = []
        self.deleted: list[str] = []

    def chat_postMessage(self, *, text: str, **_: Any) -> dict[str, str]:
        self.posts.append(text)
        return {"ts": "1.0"}

    def chat_update(self, *, text: str, **_: Any) -> None:
        self.updates.append(text)

    def chat_delete(self, *, ts: str, **_: Any) -> None:
        self.deleted.append(ts)


@pytest.mark.parametrize(
    ("sid", "answer", "final"),
    [
        ("abc12345", "ya está", "ya está"),  # answers at once
        ("abc12345", None, "última"),  # live terminal: polled from the transcript
        ("", None, "aquí"),  # could not start: says where it failed
    ],
)
def test_a_new_session_posts_its_answer_and_removes_the_pending_note(
    monkeypatch: pytest.MonkeyPatch, sid: str, answer: str | None, final: str
) -> None:
    engine = FakeEngine("claude", sid=sid, answer=answer)
    install(monkeypatch, engine)
    monkeypatch.setattr(ui.time, "sleep", lambda s: None)
    slack = Slack()
    ui.open_new_session(
        slack, "C1", "1.0", "hola", "U1", logging.getLogger("t"), engine=engine, cwd="/tmp"
    )  # type: ignore[arg-type]
    # While the answer is awaited the thread already names its session.
    assert all(sid[:8] in u for u in slack.updates) and bool(slack.updates) == bool(sid)
    assert slack.posts[-1] == final and slack.deleted == ["1.0"]


@pytest.mark.parametrize(
    ("package", "forbidden"),
    [
        ("terminals/src", "slackbridge|slack_sdk|slack_bolt|claude_sessions|codex_sessions"),
        ("claude-sessions/src", "slackbridge|slack_sdk|slack_bolt|codex_sessions"),
        ("codex-sessions/src", "slackbridge|slack_sdk|slack_bolt|claude_sessions"),
        ("slack-bridge/src", "codex_sessions"),
    ],
)
def test_layers_only_point_inward(package: str, forbidden: str) -> None:
    """Rule: terminals know no agent, agents know no conversation, and the gateway names no
    engine it can discover. Control: the pattern does match an import."""
    pattern = re.compile(rf"^\s*(from|import) ({forbidden})\b", re.M)
    assert pattern.search(f"from {forbidden.split('|')[0]} import x")
    files = list((APPS / package).rglob("*.py"))
    assert files
    assert not [str(f) for f in files if pattern.search(f.read_text())]


def test_the_health_command_lists_whatever_is_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: an engine that is missing must not break the command that says so."""
    from types import SimpleNamespace

    from slackbridge.listeners import commands

    install(monkeypatch, FakeEngine("claude"))
    monkeypatch.setattr(commands, "_bg", lambda fn: fn())
    handlers: dict[str, Any] = {}
    app = SimpleNamespace(command=lambda name: lambda fn: handlers.setdefault(name, fn))
    commands.register(app, make_config())  # type: ignore[arg-type]
    said: list[str] = []
    handlers["/sessions"](
        ack=lambda: None,
        command={"user_id": HUMAN, "text": "health"},
        respond=said.append,
        client=None,
        logger=logging.getLogger("t"),
    )
    assert "Claude" in said[0] and "Codex" not in said[0]
