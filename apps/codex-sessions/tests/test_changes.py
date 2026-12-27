"""What a change to Codex's state database means, and when it is read at all."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from codex_sessions import changes, state

SID = "019a0000-0000-7000-8000-000000000001"


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    found = tmp_path / "codex"
    (found / "sessions").mkdir(parents=True)
    monkeypatch.setenv("CODEX_HOME", str(found))
    with sqlite3.connect(found / "state_5.sqlite") as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE threads (id, name, archived, updated_at_ms)")
        db.execute("INSERT INTO threads VALUES (?, 'first', 0, 0)", (SID,))
    return found


def _reads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    count: list[int] = []
    real = state.thread_metadata

    def counted() -> dict[str, dict[str, object]]:
        count.append(1)
        return real()

    monkeypatch.setattr(changes, "thread_metadata", counted)
    return count


def test_a_change_nothing_wrote_does_not_read_the_database(
    monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    """Rule: the database is read only when it or its log was written since the last read.

    SQLite opens -wal and -shm for writing even to read, and closing them is heard as a change: a
    stream that read at each one read again at the next, without end (0.8 GB/s, nothing written,
    2026-12-27). Control: a write by Codex is read, and says which session changed."""
    seen = changes.Changes()
    reads = _reads(monkeypatch)
    wal, shm = home / "state_5.sqlite-wal", home / "state_5.sqlite-shm"
    for _ in range(5):  # what reading leaves behind: closes of -wal and -shm
        assert seen.changes(wal, "modified") == []
        assert seen.changes(shm, "modified") == []
    assert reads == []
    with sqlite3.connect(home / "state_5.sqlite") as db:
        db.execute("UPDATE threads SET name = 'renamed' WHERE id = ?", (SID,))
    assert seen.changes(wal, "modified") == [(SID, "changed")]
    assert reads == [1]
    assert seen.changes(wal, "modified") == []  # and its own read is not news again
    assert reads == [1]
