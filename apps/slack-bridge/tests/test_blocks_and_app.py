"""Block Kit rendering, channel purge ordering, and offline construction of the Bolt app."""

from __future__ import annotations

import json
from logging import getLogger
from pathlib import Path
from typing import Any

import pytest
from agent_sessions.testing import FakeEngine
from conftest import CONTROL, HUMAN, Bridge, FakeSlack, bolt_client

from slackbridge import purge
from slackbridge.blocks import result_blocks, session_card, sessions_blocks
from slackbridge.bolt_app import build_app
from slackbridge.listeners import actions


def _action_ids(blocks: list[dict[str, Any]]) -> list[str]:
    return [
        element["action_id"]
        for block in blocks
        if block.get("type") == "actions"
        for element in block["elements"]
    ]


def _menu_ids(blocks: list[dict[str, Any]]) -> list[str]:
    """The card's ⋯ options, as the ``sess_<action>`` they route to."""
    return [
        "sess_" + option["value"].split("|", 1)[0]
        for block in blocks
        if (block.get("accessory") or {}).get("type") == "overflow"
        for option in block["accessory"]["options"]
    ]


class TestBlocks:
    def test_card_has_one_menu_and_no_button_row(self) -> None:
        """Rule: a listing card is one section with a ⋯ menu — no row of five buttons."""
        row = {"sid": "abc12345-x", "short": "abc12345", "status": "busy", "pid": 42}
        blocks = session_card(row)
        assert [b["type"] for b in blocks] == ["section"]
        assert blocks[0]["accessory"]["action_id"] == "sess_menu"
        assert all(o["value"].endswith("|abc12345-x") for o in blocks[0]["accessory"]["options"])

    def test_live_session_card_offers_close_and_stop(self) -> None:
        row = {
            "sid": "abc12345-x",
            "short": "abc12345",
            "status": "busy",
            "pid": 42,
            "engine": "agent",
            "title": "t",
            "project": "/p",
            "started": "01-01 10:00",
        }
        ids = _menu_ids(session_card(row))
        assert "sess_close" in ids
        assert "sess_stop" in ids

    def test_live_idle_session_card_offers_clear(self) -> None:
        row = {
            "sid": "abc12345-x",
            "short": "abc12345",
            "status": "idle",
            "pid": 42,
            "engine": "agent",
            "title": "t",
            "project": "/p",
            "started": "01-01 10:00",
        }
        assert "sess_clear" in _menu_ids(session_card(row))

    def test_working_session_card_hides_clear(self) -> None:
        row = {
            "sid": "abc12345-x",
            "short": "abc12345",
            "status": "busy",
            "pid": 42,
            "engine": "agent",
            "title": "t",
            "project": "/p",
            "started": "01-01 10:00",
        }
        assert "sess_clear" not in _menu_ids(session_card(row))

    def test_closed_session_card_hides_close_and_stop(self) -> None:
        row = {
            "sid": "abc12345-x",
            "short": "abc12345",
            "status": "idle",
            "pid": None,
            "engine": "codex",
            "title": "t",
            "project": "",
            "started": "01-01 10:00",
        }
        ids = _menu_ids(session_card(row))
        assert "sess_close" not in ids
        assert "sess_stop" not in ids
        assert "sess_continue" in ids

    @staticmethod
    def _heading(row: dict[str, Any]) -> str:
        text = session_card(row)[0]["text"]["text"]
        return str(text).split("\n", 1)[0]

    def test_card_names_the_session_so_two_alike_sessions_can_be_told_apart(self) -> None:
        """Rule: a named session shows its name in bold before the title."""
        row = {
            "sid": "abc12345-x",
            "short": "abc12345",
            "status": "busy",
            "pid": 42,
            "name": "support-worker",
            "title": "[Pasted text #1]",
        }
        assert self._heading(row) == "🟠 *support-worker*  ·  [Pasted text #1]"

    def test_card_does_not_repeat_an_auto_name_equal_to_the_title(self) -> None:
        """Rule: when the name is the title (Claude's auto name), it is shown once."""
        row = {
            "sid": "abc12345-x",
            "short": "abc12345",
            "status": "idle",
            "pid": 42,
            "name": "Pantalla oscura",
            "title": "Pantalla oscura",
        }
        assert self._heading(row) == "🟢 *Pantalla oscura*"

    def test_card_without_a_name_keeps_the_title_heading(self) -> None:
        """Rule: closed sessions carry no name; the card looks as it did before."""
        row = {
            "sid": "abc12345-x",
            "short": "abc12345",
            "status": "idle",
            "pid": None,
            "title": "Estado de V",
        }
        assert self._heading(row) == "🟢 *Estado de V*"

    def test_refresh_button_carries_the_filter_so_a_refresh_reproduces_the_view(self) -> None:
        blocks = sessions_blocks([], {"all": True, "live": False, "query": "payments"})
        footer = next(b for b in blocks if b.get("block_id") == "sess_footer")
        refresh = next(e for e in footer["elements"] if e["action_id"] == "sess_refresh")
        assert '"query": "payments"' in refresh["value"]

    def test_result_blocks_truncate_a_huge_answer(self) -> None:
        blocks = result_blocks("abc12345", "x" * 10000)
        assert len(blocks[0]["text"]["text"]) < 3600

    def test_full_session_id_travels_in_the_button_value(self) -> None:
        blocks = result_blocks("abc12345-6789-full-id", "hola")
        assert all(
            element["value"] == "abc12345-6789-full-id"
            for block in blocks
            if block.get("type") == "actions"
            for element in block["elements"]
        )


class FakeAPI:
    """Minimal stand-in for :class:`slackbridge.api.SlackAPI`."""

    def __init__(self, messages: list[dict[str, Any]], replies: dict[str, list[dict[str, Any]]]):
        self._messages = messages
        self._replies = replies
        self.deleted: list[str] = []

    def iter_history(self, channel: str) -> list[dict[str, Any]]:
        return self._messages

    def replies(self, channel: str, ts: str, limit: int = 200) -> list[dict[str, Any]]:
        return self._replies.get(ts, [])

    def delete(self, channel: str, ts: str) -> bool:
        self.deleted.append(ts)
        return True


class TestChannelPurge:
    def test_thread_replies_are_collected_before_their_parent(self) -> None:
        api = FakeAPI(
            messages=[{"ts": "100.0", "reply_count": 2}, {"ts": "90.0"}],
            replies={"100.0": [{"ts": "100.0"}, {"ts": "101.0"}, {"ts": "102.0"}]},
        )
        order = purge.collect_timestamps(api, "C1")  # type: ignore[arg-type]
        assert order == ["101.0", "102.0", "100.0", "90.0"]

    def test_purge_reports_what_it_deleted(self) -> None:
        api = FakeAPI(messages=[], replies={})
        result = purge.purge("C1", ["1", "2"], [api], pause=0)  # type: ignore[list-item]
        assert result == {"total": 2, "deleted": 2, "failed": []}
        assert api.deleted == ["1", "2"]


class TestBoltApp:
    def test_app_builds_without_connecting_and_registers_every_handler(
        self, bridge: Bridge, slack: FakeSlack
    ) -> None:
        app = build_app(bridge.channel, lambda message: None)
        # 3 slash commands + 10 button actions + the ⋯ menu + 2 modals + 2 events
        assert len(app._listeners) == 18
        assert slack.calls == []


def test_a_session_listed_twice_gets_one_card_and_unique_block_ids() -> None:
    from slackbridge.blocks import sessions_blocks

    sid = "29d4e18e-0000-0000-0000-000000000000"
    rows = [
        {"sid": sid, "short": "29d4e18e", "status": "closed", "title": "old"},
        {"sid": sid, "short": "29d4e18e", "status": "idle", "pid": 42, "title": "live"},
        {"sid": "other", "short": "other", "status": "idle", "pid": 7, "title": "x"},
    ]
    blocks = sessions_blocks(rows)
    ids = [b["block_id"] for b in blocks if "block_id" in b]
    assert len(ids) == len(set(ids))
    titles = " ".join(b["text"]["text"] for b in blocks if b.get("type") == "section")
    assert "live" in titles and "old" not in titles


def test_block_ids_stay_unique_when_short_ids_collide() -> None:
    from slackbridge.blocks import sessions_blocks

    rows = [
        {"sid": "aaaaaaaa-1", "short": "aaaaaaaa", "status": "idle", "pid": 1, "title": "one"},
        {"sid": "aaaaaaaa-2", "short": "aaaaaaaa", "status": "idle", "pid": 2, "title": "two"},
        {"short": "?", "status": "closed", "title": "no sid"},
        {"short": "?", "status": "closed", "title": "no sid either"},
    ]
    ids = [b["block_id"] for b in sessions_blocks(rows) if "block_id" in b]
    assert len(ids) == len(set(ids))


def test_live_sessions_are_sorted_by_latest_transcript_activity() -> None:
    from slackbridge.blocks import sessions_blocks

    rows = [
        {
            "sid": "old",
            "short": "old",
            "status": "idle",
            "pid": 1,
            "title": "old",
            "updated_at": 10,
        },
        {
            "sid": "new",
            "short": "new",
            "status": "idle",
            "pid": 2,
            "title": "new",
            "updated_at": 20,
        },
    ]
    sections = [b["text"]["text"] for b in sessions_blocks(rows) if b.get("type") == "section"]
    assert sections.index(next(text for text in sections if "new" in text)) < sections.index(
        next(text for text in sections if "old" in text)
    )


SID = "29d4e18e-17ea-4c7d-a7ab-ad2c0b98c6ed"


@pytest.fixture
def menu(tmp_path: Path, slack: FakeSlack, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Press one ⋯ option; what the engine was asked and what Slack was told."""
    monkeypatch.setattr(actions, "_bg", lambda fn: fn())
    engine = FakeEngine("agent", sid=SID, pid=7)
    bridge = Bridge(tmp_path, slack, engines=[engine])
    app = _FakeApp()
    actions.register(app, bridge.surface)  # type: ignore[arg-type]

    def press(value: str, user: str = HUMAN) -> tuple[FakeEngine, list[Any]]:
        answers: list[Any] = []
        app.handlers["sess_menu"](
            ack=lambda: None,
            body={
                "user": {"id": user},
                "trigger_id": "T1",
                "channel": {"id": CONTROL},
                "container": {"type": "message", "message_ts": "1.1", "channel_id": CONTROL},
                "message": {"ts": "1.1"},
                "actions": [{"action_id": "sess_menu", "selected_option": {"value": value}}],
            },
            client=bolt_client(),
            respond=answers.append,
            logger=getLogger("t"),
        )
        return engine, answers

    return press


class _FakeApp:
    """Captures ``@app.action`` handlers so the menu can be driven without Slack."""

    def __init__(self) -> None:
        self.handlers: dict[str, Any] = {}

    def action(self, action_id: str) -> Any:
        def register(fn: Any) -> Any:
            self.handlers[action_id] = fn
            return fn

        return register


def test_menu_routes_last_and_stop_to_their_handlers(menu: Any) -> None:
    """Rule: a ⋯ option does what its old button did, on the full session id."""
    assert menu(f"last|{SID}")[0].sent[-1][:2] == (SID, "")
    assert menu(f"stop|{SID}")[0].acted == ["interrupt 7"]


def test_menu_routes_clear_to_a_live_session(menu: Any) -> None:
    assert menu(f"clear|{SID}")[0].sent[-1][:2] == (SID, "/clear")


def test_clear_and_compact_are_not_sent_to_a_closed_session(menu: Any, slack: FakeSlack) -> None:
    """Rule: a TUI command resumed with ``-p`` is plain text for the model."""
    engine, _ = menu(f"last|{SID}")
    engine.pid, before = None, len(engine.sent)
    for word in ("clear", "compact"):
        menu(f"{word}|{SID}")
    assert len(engine.sent) == before
    assert ["solo aplica a sesiones vivas" in p["text"] for p in slack.posts[-2:]] == [True, True]


def test_menu_continue_opens_the_instruction_modal(menu: Any, slack: FakeSlack) -> None:
    """Rule: ▶️ Continuar from the menu opens the same modal as the button."""
    menu(f"continue|{SID}")
    [opened] = slack.of("views.open")
    view = opened["view"] if isinstance(opened["view"], dict) else json.loads(opened["view"])
    assert view["callback_id"] == "continue_modal"


def test_menu_close_asks_for_confirmation_and_closes_nothing(menu: Any) -> None:
    """Rule: an overflow option has no confirm dialog, so Cerrar answers with the confirmed
    ✗ Cerrar button (ephemeral) and does not terminate anything by itself."""
    engine, [payload] = menu(f"close|{SID}")
    assert engine.acted == []
    assert payload["response_type"] == "ephemeral"
    buttons = [e for b in payload["blocks"] if b["type"] == "actions" for e in b["elements"]]
    assert [b["action_id"] for b in buttons] == ["sess_close"]
    assert buttons[0]["value"] == SID and "confirm" in buttons[0]


def test_a_stranger_presses_nothing(menu: Any) -> None:
    for key in ("stop", "close"):
        engine, answers = menu(f"{key}|{SID}", user="U0STRANGER")
        assert engine.acted == [] and answers == []
