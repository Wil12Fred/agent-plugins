"""The ledger: an item is recorded, handed again only when nobody took it, and never lost."""

from __future__ import annotations

import json
import multiprocessing
from pathlib import Path

import pytest
from conftest import ALERT_TEXT, ALERTS, HUMAN, QA, SELF_USER, TS, TS2, World, reply, top
from opscore.errors import ConfigError, NotFoundError, ValidationError

from agent_sessions import items
from agent_sessions.items import ItemLedger
from agent_sessions.ports import SELF
from agent_sessions.testing import FakeChannel


@pytest.fixture
def ledger(tmp_path: Path) -> ItemLedger:
    return ItemLedger(tmp_path / "state" / "items.json")


def admit(ledger: ItemLedger, channel: str = QA, ts: str = TS) -> bool:
    return ledger.admit(channel=channel, ts=ts, kind="question", ticket=None, permalink="")


def test_a_dispatched_item_is_written_in_the_files_own_shape(world: World) -> None:
    world.deliver(top(ALERT_TEXT))
    data = json.loads((world.tmp / "items.json").read_text())
    assert data["version"] == 1
    entry = data["items"][f"{ALERTS}:{TS}"]
    assert (entry["kind"], entry["ticket"], entry["status"]) == ("alert", "ABC-123", "dispatched")
    assert entry["permalink"] == f"https://chat.example.com/{ALERTS}/{TS}"
    assert [h["by"] for h in entry["history"]] == ["bridge"] and entry["handler"] is None


def test_an_item_is_admitted_once(ledger: ItemLedger) -> None:
    assert admit(ledger) and not admit(ledger) and admit(ledger, ts=TS2)


@pytest.mark.parametrize("status", ["done", "skipped", "taken-by-other", "DONE"])
def test_a_reply_in_a_closed_ledger_thread_is_not_routed(world: World, status: str) -> None:
    """Rule: the ledger alone routes replies while the item is open. Control: before closing."""
    world.deliver(top("duda", channel=QA))
    world.restart("untracked.json").deliver(reply("¿algo?", channel=QA))
    assert len(world.prompts) == 2
    world.core.ledger.set_status(f"{QA}:{TS}", status)
    world.restart("untracked2.json").deliver(reply("gracias", channel=QA, ts="1795564602.0"))
    assert len(world.prompts) == 2


def test_the_trackers_closing_statuses_are_configured(world: World) -> None:
    world.deliver(top(ALERT_TEXT))
    world.core.ledger.set_status(f"{ALERTS}:{TS}", "QA - Released")
    world.environ = {"SLACKBRIDGE_TERMINAL_STATUSES": "QA - Released, Closed - Done"}
    world.restart("u.json").deliver(reply("x"))
    assert len(world.prompts) == 1
    world.environ = {}
    world.restart("u2.json").deliver(reply("x"))
    assert len(world.prompts) == 2  # control


def test_ledger_routed_replies_exclude_ignored_users_and_ourselves(world: World) -> None:
    world.deliver(top("duda", channel=QA))
    world.restart("u.json")
    world.deliver(reply("x", channel=QA, user=HUMAN))
    world.deliver(reply("x", channel=QA, user=SELF_USER, kind=SELF, ts="1795564602.0"))
    assert len(world.prompts) == 1


def test_a_tracked_thread_is_routed_even_when_its_item_is_closed(world: World) -> None:
    """Rule: the two sources are a union; the ledger adds threads and removes none."""
    world.deliver(top(ALERT_TEXT))
    world.core.ledger.set_status(f"{ALERTS}:{TS}", "done")
    world.deliver(reply("reabrir"))
    assert len(world.prompts) == 2


# --- keys ---------------------------------------------------------------------
CHAT = FakeChannel()


@pytest.mark.parametrize(
    "raw",
    [
        f"{ALERTS}:{TS}",
        CHAT.link(ALERTS, TS),
        CHAT.link(ALERTS, TS2, TS),
        f"  <{CHAT.link(ALERTS, TS)}>  ",
    ],
)
def test_keys_and_links_parse(ledger: ItemLedger, raw: str) -> None:
    assert items.parse_key(raw, ledger, [CHAT.parse_link]) == f"{ALERTS}:{TS}"


@pytest.mark.parametrize("raw", ["", "C1", "C1:abc", "https://example.test/x/p123"])
def test_a_malformed_key_is_refused(ledger: ItemLedger, raw: str) -> None:
    with pytest.raises(ValidationError):
        items.parse_key(raw, ledger, [CHAT.parse_link])


def test_any_key_the_ledger_holds_is_a_key(ledger: ItemLedger) -> None:
    """Rule: another service's message ids are not times."""
    admit(ledger, channel="room", ts="m-1")
    assert items.parse_key("room:m-1", ledger) == "room:m-1"


# --- statuses -------------------------------------------------------------------
def test_a_question_takes_its_vocabulary_and_an_alert_any_status() -> None:
    for status in ("in-progress", "done", "skipped"):
        assert items.validate_status("question", status) == status
    for status in ("Closed - Done", "dispatched", "taken-by-other", "  "):
        with pytest.raises(ValidationError):
            items.validate_status("question", status)
    assert items.validate_status("alert", " QA - In Review ") == "QA - In Review"
    with pytest.raises(ValidationError):
        items.validate_status("alert", "   ")


# --- the file ---------------------------------------------------------------------
def test_a_corrupt_ledger_is_refused_and_left_alone(ledger: ItemLedger) -> None:
    """Rule: unreadable is not empty; empty would mean "re-send everything"."""
    ledger.path.parent.mkdir(parents=True)
    ledger.path.write_text("{not json")
    with pytest.raises(ConfigError):
        admit(ledger)
    assert ledger.path.read_text() == "{not json"


def test_setting_an_unknown_key_creates_nothing(ledger: ItemLedger) -> None:
    with pytest.raises(NotFoundError):
        ledger.set_status(f"{QA}:{TS}", "done")
    assert ledger.all() == []


def test_rows_are_in_message_order_whatever_the_ids(ledger: ItemLedger) -> None:
    for ts in (TS2, "m-1", TS):
        admit(ledger, ts=ts)
    assert [r["ts"] for r in ledger.all()] == ["m-1", TS, TS2]


def _admit_many(path: str, channel: str, count: int) -> None:
    ledger = ItemLedger(Path(path))
    for i in range(count):
        admit(ledger, channel, f"1795564509.{i:06d}")


def test_two_concurrent_writers_lose_no_entry(ledger: ItemLedger) -> None:
    """Rule: the listener and the CLI write together; read-modify-write holds the lock."""
    ctx = multiprocessing.get_context("fork")
    procs = [
        ctx.Process(target=_admit_many, args=(str(ledger.path), ch, 150)) for ch in ("CA", "CB")
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(60)
        assert proc.exitcode == 0
    assert len(ledger.all()) == 300
