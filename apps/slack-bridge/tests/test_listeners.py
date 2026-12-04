"""Slash commands, modals and the home tab, as thin callers of the session manager's sessions."""

from __future__ import annotations

from logging import getLogger
from pathlib import Path
from typing import Any

import pytest
from agent_sessions.testing import FakeEngine
from conftest import CONTROL, HUMAN, SID, STRANGER, TS, Bridge, FakeSlack

from slackbridge.listeners import commands, views
from slackbridge.ui import stream_dispatch

LOG = getLogger("t")


class Agent(FakeEngine):
    models = ("opus", "haiku")
    headless = True


class Plain(FakeEngine):
    def status_label(self, row: dict[str, Any]) -> str:
        return "working"


ROW = {
    "engine": "agent",
    "sid": SID,
    "short": SID[:8],
    "status": "idle",
    "started": "x",
    "title": "panel",
    "project": "/p/panel",
    "pid": 7,
}


@pytest.fixture
def bridge(tmp_path: Path, slack: FakeSlack, monkeypatch: pytest.MonkeyPatch) -> Bridge:
    monkeypatch.setattr(commands, "_bg", lambda fn: fn())
    engines = [Agent("agent", sid=SID, pid=7, rows=[ROW]), Plain("codex", wake_word="codex")]
    return Bridge(tmp_path, slack, engines=engines)


def run(fn: Any, bridge: Bridge, text: str = "", user: str = HUMAN, **more: Any) -> list[Any]:
    answers: list[Any] = []
    extra = {"client": bridge.channel.api.client} if fn is commands.sessions_command else {}
    fn(
        ack=lambda *a: None,
        command={"text": text, "user_id": user, "channel_id": CONTROL, **more},
        respond=answers.append,
        logger=LOG,
        surface=bridge.surface,
        **extra,
    )
    return answers


def test_the_help_names_what_is_installed(bridge: Bridge) -> None:
    """Rule: engines and models are the plugins', not a list kept here."""
    [text] = run(commands.sessions_command, bridge, "help")
    assert "(Codex y Agent)" in text and "(Agent; si no, Codex)" in text
    assert "`/new [opus|haiku] <prompt>` — crea una sesión Agent nueva" in text


def test_a_listing_shows_each_engines_badge_and_state(bridge: Bridge) -> None:
    bridge.engines[1]._rows = [{**ROW, "engine": "codex", "sid": "c", "short": "c"}]
    run(commands.sessions_command, bridge)
    [post] = bridge.slack.posts
    cards = [b["text"]["text"] for b in post["blocks"] if b.get("accessory")]
    assert any("AGENT" in c and "  ·  idle  ·  " in c for c in cards)
    assert any("CODEX" in c and "  ·  working  ·  " in c for c in cards)


def test_a_command_goes_to_the_session_and_says_who_reads_it(bridge: Bridge) -> None:
    [answer] = run(commands.process_command, bridge, f"{SID[:8]} haz esto")
    assert answer["text"] == "agent: haz esto"
    assert bridge.engines[0].sent[-1][2].endswith("enviar por Slack.)")


@pytest.mark.parametrize(
    ("text", "model", "prompt"),
    [("opus haz", "opus", "haz"), ("haz opus", "", "haz opus"), ("sonnet haz", "", "sonnet haz")],
)
def test_new_takes_a_model_the_engine_has(
    bridge: Bridge, text: str, model: str, prompt: str
) -> None:
    run(commands.new_command, bridge, text)
    assert bridge.opened == [("agent", prompt)]
    assert bridge.engines[0].started[-1]["model"] == model


def test_without_an_engine_new_says_so(bridge: Bridge) -> None:
    bridge.engines = []
    assert run(commands.new_command, bridge.restart(), "haz") == [commands.NO_ENGINE]
    [text] = run(commands.sessions_command, bridge, "help")
    assert "`/new <prompt>` — crea una sesión nueva" in text


@pytest.mark.parametrize(
    "fn", [commands.sessions_command, commands.process_command, commands.new_command]
)
def test_a_stranger_is_refused(bridge: Bridge, fn: Any) -> None:
    assert run(fn, bridge, f"{SID} x", user=STRANGER) == ["⛔ No autorizado."]
    assert bridge.sent == [] and bridge.opened == []


class _FakeApp:
    def __init__(self) -> None:
        self.views: dict[str, Any] = {}

    def view(self, name: str) -> Any:
        return lambda fn: self.views.setdefault(name, fn)


def test_the_new_modal_answers_without_a_terminal(
    bridge: Bridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Inline:
        def __init__(self, target: Any, **_: Any) -> None:
            self.start = target

    monkeypatch.setattr(views.threading, "Thread", Inline)
    app = _FakeApp()
    views.register(app, bridge.surface)  # type: ignore[arg-type]
    view = {
        "private_metadata": f'{{"channel": "{CONTROL}", "thread_ts": "{TS}"}}',
        "state": {"values": {"prompt": {"val": {"value": "haz"}}}},
    }

    def submit() -> str:
        body = {"user": {"id": HUMAN}}
        client = bridge.channel.api.client
        app.views["new_modal"](ack=lambda: None, body=body, view=view, client=client, logger=LOG)
        return str(bridge.slack.of("chat.update")[-1]["text"])

    assert submit() == "hecho"
    assert bridge.engines[0].started[-1]["terminal"] == "headless"
    bridge.engines[0].headless = False  # type: ignore[attr-defined]
    assert "cannot answer without a terminal" in submit()


def test_a_running_instruction_is_streamed_and_its_answer_is_a_new_message(
    bridge: Bridge,
) -> None:
    """Rule: the final post raises a notification; the progress note goes away."""
    client = bridge.channel.api.client
    stream_dispatch(client, bridge.surface, CONTROL, SID, "haz", LOG, mention=HUMAN, thread_ts=TS)
    pending, final = bridge.slack.posts
    assert pending["text"] == f"⏳ `{SID[:8]}` ▶️ haz"
    assert final["text"] == f"<@{HUMAN}> agent: haz" and final["thread_ts"] == TS
    assert len(bridge.slack.of("chat.delete")) == 1


def test_a_slow_progress_update_never_overwrites_the_answer(
    bridge: Bridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule, with real threads: the poller writes only while the answer has not been posted; a
    read that finishes late must not. Control: while it runs, progress is shown."""
    import itertools
    import time

    engine, grown = bridge.engines[0], itertools.count()
    bridge.env = {"SLACK_STREAM_SECONDS": "0.005"}
    bridge.restart()

    def last(sid: str) -> str:
        time.sleep(0.03)
        return f"va {next(grown)}"

    def dispatch(sid: str, instruction: str, **_: Any) -> str:
        time.sleep(0.13)
        return "listo"

    real = bridge.slack.call

    def slow(client: Any, method: str, **kw: Any) -> Any:
        if method == "chat.update":
            time.sleep(0.01)
        return real(client, method, **kw)

    from slackbridge import ui

    monkeypatch.setattr(ui, "JOIN_SECONDS", 0)  # a read that takes longer than the wait for it
    monkeypatch.setattr(engine, "last_response", last)
    monkeypatch.setattr(engine, "dispatch", dispatch)
    monkeypatch.setattr(bridge.slack, "call", slow)
    for _ in range(5):
        bridge.slack.calls.clear()
        client = bridge.channel.api.client
        stream_dispatch(client, bridge.surface, CONTROL, SID, "haz", LOG, thread_ts=TS)
        time.sleep(0.05)
        methods = [m for m, _, _ in bridge.slack.calls]
        final = max(i for i, m in enumerate(methods) if m == "chat.postMessage")
        assert "chat.update" in methods[:final], "progress was shown"
        assert methods[final:] == ["chat.postMessage", "chat.delete"]


def test_what_the_wait_left_running_keeps_its_message_up_to_date(
    bridge: Bridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the modal's message is edited with each progress; the answer is a new one."""
    from agent_sessions.ports import Turn

    turns = [Turn("t0", False, "vieja"), Turn("t1", True, "uno"), Turn("t1", True, "dos")]
    turns.append(Turn("t1", False, "final"))
    engine = bridge.engines[0]
    monkeypatch.setattr(engine, "pid", 7)
    read = lambda sid, turn="": turns.pop(0) if len(turns) > 1 else turns[0]  # noqa: E731
    monkeypatch.setattr(engine, "turn", read, raising=False)
    client = bridge.channel.api.client
    stream_dispatch(client, bridge.surface, CONTROL, SID, "haz", LOG, mention=HUMAN, thread_ts=TS)
    updates = [u["text"] for u in bridge.slack.of("chat.update")]
    assert [("uno" in u, "dos" in u) for u in updates] == [(True, False), (False, True)]
    assert bridge.slack.posts[-1]["text"] == f"<@{HUMAN}> final"
    assert bridge.slack.posts[-1]["thread_ts"] == TS and len(bridge.slack.of("chat.delete")) == 2
