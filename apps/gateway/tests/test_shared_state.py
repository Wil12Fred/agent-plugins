"""The state file has two writers: the service and the command that restarts a worker."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from gateway.items import ItemLedger
from gateway.queue import AlertStore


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
