"""The item tools a handed-over session calls instead of the `items set` command line."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import QA, TS
from opscore.errors import NotFoundError, ValidationError

from agent_sessions import mcp_server
from agent_sessions.items import ItemLedger

KEY = f"{QA}:{TS}"


@pytest.fixture
def ledger(tmp_path: Path) -> ItemLedger:
    led = ItemLedger(tmp_path / "items.json")
    led.admit(channel=QA, ts=TS, kind="question", ticket=None, permalink="")
    return led


def test_rule_item_set_records_the_status_and_the_history(ledger: ItemLedger) -> None:
    """Rule: the tool writes what `items set` writes, and says who recorded it."""
    out = mcp_server.call("item_set", {"key": KEY, "status": "in-progress"}, ledger, "worker-a")
    assert out["status"] == "in-progress"
    entry = ledger.get(KEY)
    assert entry is not None and entry["history"][-1]["by"] == "worker-a"


def test_rule_item_set_refuses_a_status_a_question_cannot_take(ledger: ItemLedger) -> None:
    """Rule: the same validation as the command line — a question takes three statuses only."""
    with pytest.raises(ValidationError):
        mcp_server.call("item_set", {"key": KEY, "status": "resolved"}, ledger, "w")
    entry = ledger.get(KEY)
    assert entry is not None and entry["status"] == "dispatched"


def test_rule_an_unknown_or_malformed_key_is_refused_never_created(ledger: ItemLedger) -> None:
    """Rule: only the session manager creates items; a typo cannot invent one."""
    with pytest.raises(NotFoundError):
        mcp_server.call("item_set", {"key": f"{QA}:1.2", "status": "done"}, ledger, "w")
    with pytest.raises(ValidationError, match="not an item key"):
        mcp_server.call("item_get", {"key": "https://chat.example.com/x"}, ledger, "w")
    assert [e for e in json.loads(ledger.path.read_text())["items"]] == [KEY]


def test_rule_nothing_to_set_is_an_error_not_a_silent_history_line(ledger: ItemLedger) -> None:
    """Rule: a call with only a key changes nothing and says so."""
    with pytest.raises(ValidationError, match="nothing to set"):
        mcp_server.call("item_set", {"key": KEY}, ledger, "w")


def test_item_get_returns_the_entry(ledger: ItemLedger) -> None:
    """Control: reading works on a known key."""
    out = mcp_server.call("item_get", {"key": KEY}, ledger, "w")
    assert out["key"] == KEY and out["kind"] == "question"


def test_the_tools_are_listed_with_the_names_the_skill_uses() -> None:
    """The plugin's skill names item_get and item_set; renaming one breaks it silently."""
    assert [t["name"] for t in mcp_server.TOOLS] == ["item_get", "item_set"]


def test_rule_a_key_the_ledger_holds_is_accepted_whatever_its_shape(tmp_path: Path) -> None:
    """Rule: a channel whose ids are not `UPPER:digits.digits` still works, as `items set` does."""
    led = ItemLedger(tmp_path / "items.json")
    led.admit(channel="room-7", ts="abc123", kind="question", ticket=None, permalink="")
    out = mcp_server.call("item_set", {"key": "room-7:abc123", "status": "done"}, led, "w")
    assert out["status"] == "done"


def test_rule_the_caller_can_name_itself_in_the_history(ledger: ItemLedger) -> None:
    """Rule: through a shared hub, the history still says which session recorded what."""
    mcp_server.call(
        "item_set", {"key": KEY, "status": "in-progress", "by": "worker-b"}, ledger, "hub"
    )
    entry = ledger.get(KEY)
    assert entry is not None and entry["history"][-1]["by"] == "worker-b"
