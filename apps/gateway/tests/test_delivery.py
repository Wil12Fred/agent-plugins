"""Queue, grace, drain, failure notices and ensure on start, over a fake runtime."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import ALERT_TEXT, ALERTS, CONTROL, QA, TS, TS2, World, reply, route_toml, top

from gateway.ports import Outcome
from gateway.testing import FakeChannel, FakeWorker, make_core

OK = Outcome("inject", "ours, in mode")
BUSY = Outcome("busy", "mid-turn")


def test_an_alert_is_handed_to_its_worker_with_its_spec(world: World) -> None:
    world.deliver(top(ALERT_TEXT))
    [(name, prompt)] = world.worker.prompts
    assert name == "support-worker" and "ABC-123" in prompt
    assert world.core.store.pending("support-worker") == []


def test_a_busy_worker_queues_and_the_drainer_delivers_everything_in_order(world: World) -> None:
    """Rule: what cannot be delivered now waits, survives a restart and goes out as one."""
    world.worker.outcome = BUSY
    world.deliver(top(ALERT_TEXT))
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert world.prompts == [] and len(world.core.store.pending("support-worker")) == 2
    assert world.core.delivery.drain() == {"support-worker": "queued"}
    world.worker.outcome = OK
    assert world.restart().core.delivery.drain() == {"support-worker": "inject"}
    [prompt] = world.prompts
    first, second = f"{ALERTS}:{TS}", f"{ALERTS}:{TS2}"
    assert prompt.startswith("[alerta Chat] 2 mensajes pendientes, en orden:\n\n1. ")
    assert prompt.index(first) < prompt.index("\n\n2. ") < prompt.index(second)
    assert world.core.store.pending("support-worker") == []


def test_the_grace_after_a_launch_reaches_the_runtime_and_ends(world: World) -> None:
    """Rule: a worker just launched may not be listed yet; a second alert must not start two."""
    world.worker.outcome = Outcome("launch", launched=True, record={"sid": "s1"})
    world.deliver(top(ALERT_TEXT))
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert world.worker.calls == [("deliver", False), ("deliver", True)]
    assert len(world.core.store.pending("support-worker")) == 1
    world.clock.mono += 21
    assert world.core.delivery.drain() == {"support-worker": "launch"}
    assert world.core.store.worker_record("support-worker") == {"sid": "s1"}


def test_only_the_drainer_passes_over_a_worker_no_route_names(world: World) -> None:
    """Rule: prompts of a removed route are kept, not dropped."""
    world.core.store.enqueue("gone", {"key": "C:1", "prompt": "x"})
    assert world.core.delivery.drain() == {}
    assert len(world.core.store.pending("gone")) == 1


@pytest.mark.parametrize(
    "outcome", [Outcome("conflict", "not ours", advice="mirar el panel"), Outcome("error", "x")]
)
def test_a_failed_hand_over_is_announced_recorded_and_dropped(
    world: World, outcome: Outcome
) -> None:
    """Rule: an alert nobody received says so where somebody looks, and in the ledger."""
    world.worker.outcome = outcome
    world.deliver(top(ALERT_TEXT))
    entry = world.core.ledger.get(f"{ALERTS}:{TS}")
    assert entry is not None and entry["status"] == "dispatch-error"
    assert entry["note"] == outcome.reason and entry["history"][-1]["by"] == "bridge"
    assert world.core.store.pending("support-worker") == []
    [post] = world.chat.posts
    link = f"<https://chat.example.com/{ALERTS}/{TS}|{ALERTS}:{TS}>"
    advice = outcome.advice or (
        "revisar el log del servicio; si no se recupera, `gateway workers restart`."
    )
    assert post["channel"] == CONTROL and post["text"] == (
        f":warning: No se pudo responder el mensaje/thread {link} porque el agente "
        f"`support-worker` no está disponible.\nMotivo: {outcome.reason}\nAcción: {advice}"
    )


def test_a_runtime_that_raises_is_a_failure_not_a_crash(world: World) -> None:
    world.worker.raises = OSError("no program")
    world.deliver(top(ALERT_TEXT))
    assert "worker failed: no program" in world.chat.posts[0]["text"]
    entry = world.core.ledger.get(f"{ALERTS}:{TS}")
    assert entry is not None and entry["status"] == "dispatch-error"


def test_a_failed_reply_is_not_written_over_the_item(world: World) -> None:
    """Rule: only the item's own hand-over marks it; a reply's failure must not close it."""
    world.deliver(top(ALERT_TEXT))
    world.core.ledger.set_status(f"{ALERTS}:{TS}", "in-progress", by="worker")
    world.worker.outcome = Outcome("error", "x")
    world.deliver(reply("más"))
    entry = world.core.ledger.get(f"{ALERTS}:{TS}")
    assert entry is not None and entry["status"] == "in-progress"


def test_the_same_failure_is_not_repeated_within_the_cooldown(world: World) -> None:
    """Rule: per worker and cause; another cause is news, and so is the same one later."""
    for n, why in enumerate(["a", "a", "b"]):
        world.worker.outcome = Outcome("error", why)
        world.deliver(top(ALERT_TEXT, ts=f"179556450{n}.0"))
    assert len(world.chat.posts) == 2
    world.clock.mono += 301
    world.worker.outcome = Outcome("error", "a")
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert len(world.chat.posts) == 3


def test_a_notice_that_did_not_arrive_does_not_silence_the_next(world: World) -> None:
    world.worker.outcome = Outcome("error", "a")
    world.chat.broken = True
    world.deliver(top(ALERT_TEXT))
    world.chat.broken = False
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert len(world.chat.posts) == 1


def test_a_notice_names_five_items_and_counts_the_rest(world: World) -> None:
    world.worker.outcome = BUSY
    for n in range(7):
        world.deliver(top(ALERT_TEXT, ts=f"179556450{n}.0"))
    world.worker.outcome = Outcome("error", "x")
    world.core.delivery.drain()
    text = world.chat.posts[0]["text"]
    assert "(+2 más)" in text and f"|{ALERTS}:1795564504.0>" in text
    assert "1795564505.0" not in text


# --- on start -----------------------------------------------------------------
def test_on_start_every_worker_is_ensured_once(tmp_path: Path, project: Path) -> None:
    toml = route_toml(project) + route_toml(
        project, name="b", channels=["C0B"], channel_triggers={}
    )
    world = World(tmp_path, toml)
    world.worker.ensured = Outcome("launch", "absent", record={"sid": "s"}, launched=True)
    assert world.core.delivery.ensure() == {"support-worker": "launch"}
    assert world.worker.calls == [("ensure", False)]
    assert world.core.store.worker_record("support-worker") == {"sid": "s"}
    assert world.core.delivery.recent("support-worker") and world.chat.posts == []


def test_a_worker_that_cannot_be_used_is_announced_on_start_once(world: World) -> None:
    """Rule: as a log line only, the first notice came eight hours later, with a lost alert."""
    world.worker.ensured = Outcome("conflict", "runs something else", advice="mirar")
    for _ in range(2):
        assert world.core.delivery.ensure() == {"support-worker": "conflict"}
    [post] = world.chat.posts
    assert post["text"] == (
        ":warning: El agente `support-worker` no está disponible.\n"
        "Motivo: runs something else\nAcción: mirar"
    )


# --- files and channels -------------------------------------------------------
def test_a_state_file_from_before_is_read_as_it_is(world: World) -> None:
    """Rule: same file, same shape; an oldest worker record was the bare session id, and an
    entry queued before several channels existed names none."""
    (world.tmp / "old.json").write_text(
        json.dumps(
            {
                "session_id": "dropped",
                "alerts": {TS: {"ticket": "ABC-1"}},
                "workers": {"support-worker": "sid-old", "w2": {"sid": "b", "tmux": "w2"}},
                "pending": {"support-worker": [{"key": f"{QA}:{TS}", "prompt": "viejo"}]},
            }
        )
    )
    core = world.restart("old.json").core
    assert core.store.worker_record("support-worker") == {"sid": "sid-old"}
    assert core.store.worker_record("w2") == {"sid": "b", "tmux": "w2"}
    assert core.delivery.drain() == {"support-worker": "inject"}
    assert world.prompts == ["viejo"]
    saved = json.loads((world.tmp / "old.json").read_text())
    assert set(saved) == {"alerts", "workers", "pending"}
    assert saved["workers"]["w2"] == {"sid": "b", "tmux": "w2"}


def test_a_notice_goes_to_the_channel_the_message_came_through(
    tmp_path: Path, project: Path
) -> None:
    """Rule: with two services, the operator of one is not told about the other's message."""
    worker = FakeWorker(outcome=Outcome("error", "x"))
    one, two = FakeChannel("one"), FakeChannel("two")
    file = tmp_path / "routes.toml"
    file.write_text(route_toml(project))
    core = make_core(
        workers=[worker],
        channels=[one, two],
        options={
            "routes_file": str(file),
            "state_file": str(tmp_path / "a.json"),
            "ledger_file": str(tmp_path / "i.json"),
            "control_channels": ["one=C1", "two=C2"],
        },
    )
    from gateway.conversation import handle

    handle(top(ALERT_TEXT), two, core)
    assert one.posts == [] and [p["channel"] for p in two.posts] == ["C2"]
