"""What a session says while it works is told, and told apart from its answer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from codex_sessions import config, drive, messages, transcripts
from codex_sessions.engine import ENGINE
from codex_sessions.transcripts import parse_session, progress, turn

STARTED = {"type": "task_started"}
DONE = {"type": "task_complete", "last_agent_message": "final {x}"}
SID = "aaaaaaaa-0000-4000-8000-000000000001"


def note(text: str, shape: str = "message") -> dict[str, Any]:
    if shape == "agent_message":
        return {"type": "agent_message", "message": text}
    content = [{"type": "output_text", "text": text}]
    return {"type": "message", "role": "assistant", "phase": "commentary", "content": content}


def write(path: Path, *payloads: dict[str, Any]) -> Path:
    rows = [{"type": "session_meta", "payload": {"id": SID, "cwd": "/tmp"}}]
    rows += [
        {
            "timestamp": f"2026-12-03T19:4{n}:00.000Z",
            "type": "response_item" if p["type"] == "message" else "event_msg",
            "payload": p,
        }
        for n, p in enumerate(payloads)
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return path


@pytest.mark.parametrize("shape", ["message", "agent_message"])
def test_the_progress_is_the_last_thing_said_in_the_running_turn(
    tmp_path: Path, shape: str
) -> None:
    path = write(tmp_path / "a.jsonl", STARTED, note("uno", shape), note("dos", shape))
    assert progress(path) == ("2026-12-03T19:42:00.000Z", "dos")


@pytest.mark.parametrize(
    "rows",
    [
        (STARTED, note("uno"), DONE),
        (STARTED, note("vieja"), DONE, STARTED),
        (STARTED, note("uno"), {"type": "turn_aborted"}),
        (
            STARTED,
            {"type": "message", "role": "user", "to": "assistant", "content": [{"text": "yo"}]},
        ),
        (),
    ],
)
def test_what_is_not_progress(tmp_path: Path, rows: tuple[dict[str, Any], ...]) -> None:
    """Rule: an answer, the previous turn's words and the person's own are not progress."""
    assert progress(write(tmp_path / "a.jsonl", *rows)) == ("", "")


def test_asking_for_a_running_session_says_it_is_running(tmp_path: Path) -> None:
    """Rule: a progress note is never passed off as the answer. Control: the answer is plain."""
    running = parse_session(write(tmp_path / "a.jsonl", STARTED, note("voy {por} aquí")))
    done = parse_session(write(tmp_path / "b.jsonl", STARTED, note("uno"), DONE))
    assert running and done
    said = drive.latest(running)
    assert "still working" in said and said.endswith("voy {por} aquí")
    assert drive.latest(done) == "final {x}"


def test_a_wait_that_ran_out_carries_the_progress_in_the_callers_language(tmp_path: Path) -> None:
    """Rule: the case reported. Control: with nothing said yet, the plain sentence."""
    running = parse_session(write(tmp_path / "a.jsonl", STARTED, note("voy {por} aquí")))
    quiet = parse_session(write(tmp_path / "b.jsonl", STARTED))
    assert running and quiet
    said: Any = drive.still_working(running, 180)
    assert "voy {por} aquí" in said and "`aaaaaaaa`" in said
    told = messages.ES[said.code].format(**said.params)
    assert "más de 3 min" in told and "Último avance" in told and "voy {por} aquí" in told
    assert "progress" not in drive.still_working(quiet, 180)


def test_a_dispatch_of_the_bare_id_shows_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    running = parse_session(write(tmp_path / "a.jsonl", STARTED, note("voy")))
    monkeypatch.setattr(drive, "find_session", lambda sid: running)
    code, text = drive.dispatch(SID, "")
    assert code == 0 and "still working" in text and text.endswith("voy")


def test_a_time_that_is_not_one_does_not_break_it() -> None:
    assert drive._clock("x") == "?"


# --- turns ------------------------------------------------------------------
def event(kind: str, turn: str, **more: Any) -> dict[str, Any]:
    return {"type": kind, "turn_id": turn, **more}


def test_the_newest_turn_and_one_by_name(tmp_path: Path) -> None:
    """Rule: a followed turn is found by its id although another one has begun since."""
    path = write(
        tmp_path / "a.jsonl",
        event("task_started", "t1"),
        event("task_complete", "t1", last_agent_message="una"),
        event("task_started", "t2"),
        note("voy"),
    )
    newest, named = turn(path), turn(path, "t1")
    assert newest and (newest.id, newest.running, newest.text) == ("t2", True, "voy")
    assert newest.at == "2026-12-03T19:43:00.000Z"
    assert named and (named.id, named.running, named.text) == ("t1", False, "una")
    assert turn(path, "t9") is None and turn(tmp_path / "none.jsonl") is None


def test_an_interrupted_turn_ended_and_so_did_an_abandoned_one(tmp_path: Path) -> None:
    """Rule: neither is followed for ever."""
    aborted = write(tmp_path / "a.jsonl", event("task_started", "t1"), event("turn_aborted", "t1"))
    left = write(tmp_path / "b.jsonl", event("task_started", "t1"), event("task_started", "t2"))
    for path in (aborted, left):
        found = turn(path, "t1")
        assert found and (found.running, found.text) == (False, "")


def test_the_engine_reads_a_turn_without_parsing_every_transcript(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "sessions").mkdir()
    write(tmp_path / "sessions" / f"rollout-{SID}.jsonl", event("task_started", "t1"), note("voy"))
    monkeypatch.setattr(config, "current", lambda: config.load(options={"home": str(tmp_path)}))
    monkeypatch.setattr(transcripts, "load_sessions", lambda: 1 / 0)
    found = ENGINE.turn(SID)
    assert found and found.text == "voy" and ENGINE.turn(SID, "t9") is None
    assert ENGINE.turn("*") is None and ENGINE.turn("") is None
