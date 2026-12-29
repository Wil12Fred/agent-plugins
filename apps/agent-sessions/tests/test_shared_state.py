"""The state file has two writers: the service and the command that restarts a worker."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from conftest import ALERT_TEXT, ALERTS, CONTROL, TS2, World, top

from agent_sessions.items import ItemLedger
from agent_sessions.queue import AlertStore


def store(path: Path) -> AlertStore:
    return AlertStore(path / "alerts.json", ItemLedger(path / "items.json"))


def test_the_service_does_not_undo_the_record_a_restart_stored(tmp_path: Path) -> None:
    """Rule: every change starts from the file. The service rewrote it from memory, the record
    of the restarted session was lost, and its worker looked like somebody else's."""
    service, command = store(tmp_path), store(tmp_path)
    service.remember_worker("w", {"sid": "before"})
    command.remember_worker("w", {"sid": "after"})
    service.enqueue("w", {"key": "C:1", "prompt": "x"})
    assert store(tmp_path).worker_record("w") == {"sid": "after"}
    assert service.worker_record("w") == {"sid": "after"}  # and it is seen at once


def test_an_old_record_belongs_to_the_default_engine_only(tmp_path: Path) -> None:
    """Rule: a pre-limit record is retained for the default engine, never handed to its
    alternative."""
    saved = store(tmp_path)
    saved.remember_worker("w", {"sid": "claude-old"})
    assert saved.worker_record("w", "claude", default_engine="claude") == {
        "sid": "claude-old"
    }
    assert saved.worker_record("w", "codex", default_engine="claude") == {}


def test_a_command_does_not_undo_what_the_service_queued(tmp_path: Path) -> None:
    service, command = store(tmp_path), store(tmp_path)
    service.enqueue("w", {"key": "C:1", "prompt": "x"})
    service.track("1.1", "ABC-1", at=service._clock())
    command.remember_worker("w", {"sid": "after"})
    assert [e["key"] for e in store(tmp_path).pending("w")] == ["C:1"]
    assert store(tmp_path).get("1.1") is not None


def test_two_writers_at_once_lose_nothing(tmp_path: Path) -> None:
    """Rule: read, change and write are one step for every process and thread."""
    stores = [store(tmp_path) for _ in range(4)]

    def work(number: int) -> None:
        for i in range(25):
            stores[number].enqueue("w", {"key": f"{number}:{i}", "prompt": "x"})

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for each in threads:
        each.start()
    for each in threads:
        each.join()
    kept = {e["key"] for e in store(tmp_path).pending("w")}
    assert kept == {f"{n}:{i}" for n in range(4) for i in range(25)}


@pytest.mark.parametrize("damage", ["{half", "[]", None])
def test_an_unreadable_file_is_not_an_empty_one(tmp_path: Path, damage: str | None) -> None:
    """Rule: what is known is kept, and the next change writes it back."""
    service = store(tmp_path)
    service.enqueue("w", {"key": "C:1", "prompt": "x"})
    if damage is None:
        service.path.unlink()
    else:
        service.path.write_text(damage)
    service.remember_worker("w", {"sid": "s"})
    data = json.loads(service.path.read_text())
    assert [e["key"] for e in data["pending"]["w"]] == ["C:1"]
    assert data["workers"] == {"w": {"sid": "s"}}


def test_the_file_keeps_its_shape(tmp_path: Path) -> None:
    """Rule: an older installation reads it after a rollback."""
    one = store(tmp_path)
    one.enqueue("w", {"key": "C:1", "prompt": "x"})
    assert set(json.loads(one.path.read_text())) == {"alerts", "workers", "pending"}


# --- a file that cannot be written -------------------------------------------------------
@pytest.fixture
def full(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """A disk that is full while ``full["now"]``."""
    state, real = {"now": True}, AlertStore._save

    def save(self: AlertStore) -> None:
        if state["now"]:
            raise OSError("No space left on device")
        real(self)

    monkeypatch.setattr(AlertStore, "_save", save)
    return state


def test_what_could_not_be_saved_is_not_forgotten(tmp_path: Path, full: dict[str, bool]) -> None:
    """Rule: memory is the authority until a save succeeds. Read back from the old file, a
    prompt just queued was lost, and one already handed over came back."""
    full["now"] = False
    one = store(tmp_path)
    one.enqueue("w", {"key": "old"})
    full["now"] = True
    one.take("w", 1)
    assert one.pending("w") == [] and one.pending_names() == []
    one.enqueue("w", {"key": "new"})
    one.remember_worker("w", {"sid": "s"})
    one.track("9.9", "ABC-1", at=one._clock())
    assert [e["key"] for e in one.pending("w")] == ["new"]
    assert one.worker_record("w") == {"sid": "s"} and one.get("9.9") is not None
    assert "No space left" in one.problem
    full["now"] = False
    one.flush()
    assert one.problem == ""
    again = store(tmp_path)
    assert [e["key"] for e in again.pending("w")] == ["new"]
    assert again.worker_record("w") == {"sid": "s"} and again.get("9.9") is not None


def test_somebody_elses_record_is_seen_even_then(tmp_path: Path, full: dict[str, bool]) -> None:
    full["now"] = False
    service, command = store(tmp_path), store(tmp_path)
    full["now"] = True
    service.enqueue("w", {"key": "new"})
    service.remember_worker("mine", {"sid": "m"})
    full["now"] = False
    command.remember_worker("other", {"sid": "o"})
    assert service.worker_record("other") == {"sid": "o"}
    assert service.worker_record("mine") == {"sid": "m"}
    service.flush()
    final = store(tmp_path)
    assert (final.worker_record("mine"), final.worker_record("other")) == (
        {"sid": "m"},
        {"sid": "o"},
    )
    assert [e["key"] for e in final.pending("w")] == ["new"]


def test_a_command_that_could_not_save_does_not_bring_back_what_was_delivered(
    tmp_path: Path, full: dict[str, bool]
) -> None:
    """Rule: a store answers only for what it changed. Found by the threads test: a command's
    retry wrote the queue as it had read it, and a prompt went out twice."""
    full["now"] = False
    service, command = store(tmp_path), store(tmp_path)
    service.enqueue("w", {"key": "a"})
    full["now"] = True
    command.remember_worker("w", {"sid": "s"})
    full["now"] = False
    service.take("w", 1)
    command.flush()
    assert service.pending("w") == [] and store(tmp_path).pending("w") == []
    assert service.worker_record("w") == {"sid": "s"}


def test_a_lock_that_cannot_be_taken_is_the_same_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = store(tmp_path)
    monkeypatch.setattr(
        "agent_sessions.queue.fcntl.flock", lambda *_: (_ for _ in ()).throw(OSError("x"))
    )
    one.enqueue("w", {"key": "a"})
    assert [e["key"] for e in one.pending("w")] == ["a"] and one.problem


def test_a_prompt_is_not_handed_over_twice_because_the_disk_is_full(
    world: World, full: dict[str, bool], caplog: pytest.LogCaptureFixture
) -> None:
    """Rule: delivered once, said once to the operator and once in the log; again only after it
    could be written. Control: with a disk, nothing is said."""
    from agent_sessions.ports import Outcome

    world.worker.outcome = Outcome("inject", record={"sid": "s"})
    world.deliver(top(ALERT_TEXT))
    for _ in range(5):
        world.core.delivery.drain()
    assert len(world.prompts) == 1
    [post] = world.chat.posts
    assert post["channel"] == CONTROL and "No space left" in post["text"]
    assert len([r for r in caplog.records if "kept in memory" in r.message]) == 1
    full["now"] = False
    world.core.delivery.drain()
    assert json.loads((world.tmp / "alerts.json").read_text())["workers"]["support-worker"]
    full["now"] = True
    world.deliver(top(ALERT_TEXT, ts=TS2))
    assert len(world.chat.posts) == 2 and len(world.prompts) == 2


def test_a_ledger_that_cannot_be_written_loses_no_alert(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: handed over unrecorded, rather than not at all."""
    monkeypatch.setattr(ItemLedger, "_store", lambda *_: (_ for _ in ()).throw(OSError("full")))
    world.deliver(top(ALERT_TEXT))
    assert len(world.prompts) == 1


# --- real threads -----------------------------------------------------------------------------
def test_alerts_drains_and_a_command_at_once_deliver_each_prompt_once(world: World) -> None:
    """Rule: every prompt exactly once and no record lost, with the listener's threads, the
    drainer and another process's writes interleaved, while some saves fail."""
    import itertools
    import random
    from concurrent.futures import ThreadPoolExecutor

    from agent_sessions.ports import Outcome

    chance, real = random.Random(7), AlertStore._save
    failing = {"on": True}

    class Busy(type(world.worker)):  # type: ignore[misc]
        def deliver(self, spec: Any, record: Any, prompt: str, *, recent: bool) -> Outcome:
            roll = chance.random()
            if roll < 0.3:
                return Outcome("busy", "mid-turn")
            if roll < 0.4:
                raise RuntimeError("boom")
            self.prompts.append((spec.session, prompt))
            return Outcome("inject", record={"sid": f"s{len(self.prompts)}"})

    def save(self: AlertStore) -> None:
        if failing["on"] and chance.random() < 0.3:
            raise OSError("full")
        real(self)

    world.worker = Busy()
    core = world.restart().core
    ticks = itertools.count(step=1000)
    core.delivery.monotonic = lambda: float(next(ticks))  # every back-off is over at once
    command = store(world.tmp)
    command.path = core.store.path

    def alert(i: int) -> None:
        world.deliver(top(f"{ALERT_TEXT} n{i}n", ts=f"17955{i:05d}.1"))

    AlertStore._save = save  # type: ignore[method-assign]
    try:
        with ThreadPoolExecutor(12) as pool:
            jobs = [pool.submit(alert, i) for i in range(60)]
            jobs += [pool.submit(core.delivery.drain) for _ in range(60)]
            jobs += [
                pool.submit(command.remember_worker, f"cli{i}", {"sid": str(i)}) for i in range(30)
            ]
            for job in jobs:
                job.result()
        failing["on"] = False
        command.flush()
        for _ in range(40):
            core.delivery.drain()
    finally:
        AlertStore._save = real  # type: ignore[method-assign]
    text = "\n".join(world.prompts)
    for i in range(60):
        assert text.count(f"Item: {ALERTS}:17955{i:05d}.1.") == 1, i
    final = json.loads(core.store.path.read_text())
    assert final["pending"] == {}
    assert {f"cli{i}" for i in range(30)} <= set(final["workers"])


def test_a_forgotten_session_stays_forgotten_while_the_file_cannot_be_written(
    tmp_path: Path, full: dict[str, bool]
) -> None:
    """Failure (review): a forget that could not be saved said it was done, and the next read
    of the file brought the session back; its queue stayed behind as well."""
    full["now"] = False
    one = store(tmp_path)
    one.remember_instance("tech-T-1", "tech")
    one.remember_worker("tech-T-1", {"sid": "s"})
    one.enqueue("tech-T-1", {"key": "k"})
    full["now"] = True
    assert one.forget_instance("tech-T-1") is False  # told: not saved
    assert one.instances() == {} and one.pending("tech-T-1") == []  # and not brought back
    full["now"] = False
    one.flush()
    again = store(tmp_path)
    assert again.instances() == {} and again.worker_record("tech-T-1") == {}
    assert again.pending_names() == []


def test_a_profile_lock_is_not_a_session_lock(tmp_path: Path) -> None:
    """Failure (review): profile `tech`'s count lock was the lock file of a session named
    `profile-tech`."""
    one = store(tmp_path)
    with one.profile_lock("tech"), one.worker_lock("profile-tech", wait=False) as held:
        assert held
