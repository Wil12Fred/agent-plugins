"""What the plugins offer beyond the port's required members."""

from __future__ import annotations

from pathlib import Path

import pytest

from claude_sessions import delivery, remotecontrol
from claude_sessions import sessions as claude
from claude_sessions.engine import ENGINE
from claude_sessions.runtime import RUNTIME, failure_advice
from claude_sessions.workerspec import ClaudeWorker

ONE = "0a1b2c3d-0000-4000-8000-000000000001"
TWO = "0a1b2c3d-0000-4000-8000-000000000002"


@pytest.fixture
def projects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "projects" / "-p"
    folder.mkdir(parents=True)
    monkeypatch.setattr(claude, "PROJECTS", folder.parent)
    return folder


def test_an_ambiguous_id_is_explained_and_an_unknown_one_is_not(projects: Path) -> None:
    """Rule (optional ``lookup_error``). Control: a full id, an unknown one and none are silent."""
    for sid in (ONE, TWO):
        (projects / f"{sid}.jsonl").write_text("")
    why = ENGINE.lookup_error(ONE[:8])
    assert "ambiguous" in why and "2 sessions" in why
    assert getattr(why, "code", "") == "claude.ambiguous"
    assert [ENGINE.lookup_error(s) for s in (ONE, "ffffffff", "")] == ["", "", ""]


def test_a_headless_start_answers_once_and_opens_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: ``terminal="headless"`` returns the answer. Control: any other opens a terminal and
    has none yet."""
    made: list[str] = []
    monkeypatch.setattr(
        delivery, "create_headless", lambda p, c, m: made.append(f"headless {m}") or (ONE, "hi")
    )
    monkeypatch.setattr(claude, "create_headless", delivery.create_headless)
    monkeypatch.setattr(
        claude, "open_terminal_session", lambda p, c, **k: made.append("terminal") or (TWO, "here")
    )
    assert ENGINE.headless is True
    started = ENGINE.start("x", tmp_path, model="m", terminal="headless")
    assert started == (ONE, "headless", "hi")
    assert ENGINE.start("x", tmp_path) == (TWO, "here", None)
    assert made == ["headless m", "terminal"]


def test_remote_status_of_names_or_of_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    live = [
        {"name": "a", "pid": 1, "kind": "interactive", "bridgeSessionId": "b"},
        {"name": "c", "pid": 2, "kind": "interactive"},
    ]
    monkeypatch.setattr(remotecontrol, "live_sessions", lambda: live)
    assert ENGINE.remote_status(["a"])["ok"] is True
    assert ENGINE.remote_status(["a", "gone"])["ok"] is False
    every = ENGINE.remote_status(None)
    assert [r["name"] for r in every["sessions"]] == ["a", "c"] and every["ok"] is False


def test_a_tmux_worker_is_restartable_and_its_record_must_be_about_it(tmp_path: Path) -> None:
    worker = ClaudeWorker("w", tmp_path)
    background = ClaudeWorker("w", tmp_path, terminal="background")
    assert RUNTIME.restartable(worker) and not RUNTIME.restartable(background)
    assert RUNTIME.session_of(worker, {"sid": ONE, "tmux": "w"}) == ONE
    assert RUNTIME.session_of(worker, {"sid": ONE, "tmux": "other"}) is None
    assert RUNTIME.session_of(worker, {"sid": ONE}) is None
    assert RUNTIME.session_of(background, {"sid": ONE}) == ONE
    assert RUNTIME.forward_hint == "SendMessage"


def test_advice_reads_in_spanish_through_its_code(tmp_path: Path) -> None:
    """Rule: the advice matches the cause, and the command is the reader's own."""
    worker = ClaudeWorker("w", tmp_path)
    spanish = RUNTIME.texts["es"]
    usual, backend = failure_advice(worker, "x"), failure_advice(worker, "backend 'b' is down")
    assert spanish[usual.code].format(command="cmd", **usual.params) == (
        "revisar `tmux attach -t w` y el log del servicio del bridge; "
        "si no se recupera, `cmd worker restart`."
    )
    assert "claude-code" in spanish[backend.code] and backend.code != usual.code


def test_a_prefix_in_two_projects_is_ambiguous(projects: Path) -> None:
    """Rule: the first project that held one match used to win, and an instruction went to
    whichever session that was. Control: a full id, and one session copied in two projects."""
    other = projects.parent / "-q"
    other.mkdir()
    (projects / f"{ONE}.jsonl").write_text("")
    (other / f"{TWO}.jsonl").write_text("")
    assert claude.resolve_sid(ONE[:8]) is None
    assert "2 sessions" in ENGINE.lookup_error(ONE[:8])
    assert claude.resolve_sid(ONE) == ONE
    (other / f"{TWO}.jsonl").unlink()
    (other / f"{ONE}.jsonl").write_text("")
    assert claude.resolve_sid(ONE[:8]) == ONE
    assert claude.resolve_sid("*") is None
