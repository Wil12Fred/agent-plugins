"""The listing shares one transcript tail with every reader that needs it."""

from __future__ import annotations

from pathlib import Path

import pytest

from claude_sessions import activity, listing, live, noted, transcripts


def test_one_row_reads_its_transcript_tail_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: one listing row reads its transcript tail once and keeps its fields unchanged."""
    sid = noted.note("11111111-2222-3333-4444-555555555555", tmp_path, "model", [])
    monkeypatch.setattr(live, "agents", lambda: [])
    monkeypatch.setattr(live, "session_files", lambda: [])

    expected = listing.list_sessions(all_projects=True)[0]
    calls: list[Path] = []
    original_tail = transcripts.tail
    original_noted_tail = noted._tail

    def count_tail(path: Path) -> list[str]:
        calls.append(path)
        return original_tail(path)

    def count_noted_tail(path: Path, most: int = noted.TAIL) -> list[str]:
        calls.append(path)
        return original_noted_tail(path, most)

    monkeypatch.setattr(transcripts, "tail", count_tail)
    monkeypatch.setattr(noted, "_tail", count_noted_tail)
    actual = listing.list_sessions(all_projects=True)[0]

    assert actual == expected  # control: the optimization must not alter a row's fields
    assert calls == [Path(transcripts.find_session(sid))]


def test_one_built_row_does_not_read_other_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a limited listing reads tails only for rows it builds; its control reads every row."""
    sids = [
        "aaaaaaaa-1111-2222-3333-444444444444",
        "bbbbbbbb-1111-2222-3333-444444444444",
        "cccccccc-1111-2222-3333-444444444444",
    ]
    for sid in sids:
        noted.note(sid, tmp_path, "model", [])
    states = [
        {"sessionId": sid, "status": "waiting", "waitingFor": "permission prompt"} for sid in sids
    ]
    monkeypatch.setattr(live, "agents", lambda: [])
    monkeypatch.setattr(live, "session_files", lambda: states)
    calls: list[Path] = []
    original_tail = transcripts.tail

    def count_tail(path: Path) -> list[str]:
        calls.append(path)
        return original_tail(path)

    monkeypatch.setattr(transcripts, "tail", count_tail)
    all_rows = listing.list_sessions(all_projects=True, limit=len(sids))
    assert len(all_rows) == len(sids)
    calls.clear()

    one_row = listing.list_sessions(all_projects=True, limit=1)

    assert one_row == all_rows[:1]
    assert calls == [Path(transcripts.find_session(one_row[0]["sid"]))]


def test_activity_shares_one_tail_with_its_readers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: activity readers share one transcript tail; standalone calls remain valid."""
    sid = noted.note("dddddddd-1111-2222-3333-444444444444", tmp_path, "model", [])
    monkeypatch.setattr(live, "session_files", lambda: [])
    calls: list[Path] = []
    original_tail = transcripts.tail

    def count_tail(path: Path) -> list[str]:
        calls.append(path)
        return original_tail(path)

    monkeypatch.setattr(transcripts, "tail", count_tail)
    expected = activity.activity(sid)
    assert calls == [Path(transcripts.find_session(sid))]  # control: standalone activity reads once
    calls.clear()
    actual = activity.activity(sid, original_tail(Path(transcripts.find_session(sid))))

    assert actual == expected  # control: supplying shared lines must preserve activity fields
    assert calls == []
