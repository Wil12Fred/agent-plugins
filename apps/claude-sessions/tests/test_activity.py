"""What a session is doing is told step by step, and only for its newest turn."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from claude_sessions import activity, live, noted, paths

SID = "11111111-2222-3333-4444-555555555555"


def said(kind: str, content: Any, **more: Any) -> dict[str, Any]:
    return {"type": kind, "message": {"role": kind, "content": content}, "timestamp": "t", **more}


def call(key: str, name: str, **given: str) -> dict[str, Any]:
    return said("assistant", [{"type": "tool_use", "id": key, "name": name, "input": given}])


def result(key: str, **more: Any) -> dict[str, Any]:
    return said("user", [{"type": "tool_result", "tool_use_id": key, "content": "x", **more}])


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> Any:
    folder = paths.PROJECTS / "-home-u-demo"
    folder.mkdir(parents=True)

    def ask(*records: dict[str, Any], status: str = "busy") -> dict[str, Any]:
        path: Path = folder / f"{SID}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
        monkeypatch.setattr(live, "session_files", lambda: [{"sessionId": SID, "status": status}])
        return activity.activity(SID)

    return ask


def test_the_steps_of_the_newest_turn_with_how_each_went(told: Any) -> None:
    """Rule: done, failed and running are told apart; the turn before is not shown."""
    now = told(
        said("user", "vieja"),
        call("0", "Bash", command="old"),
        result("0"),
        said("user", "nueva", timestamp="t2"),
        said("assistant", [{"type": "text", "text": "voy"}]),
        call("1", "Bash", command="make  check", description="Run the checks"),
        result("1"),
        call("2", "Read", file_path="/a/b.py"),
        result("2", is_error=True),
        call("3", "Bash", command="sleep 9\nls"),
    )
    assert now["running"] is True and now["since"] == "t2"
    assert [(s.get("name"), s["text"], s["state"]) for s in now["steps"]] == [
        (None, "voy", "done"),
        ("Bash", "Run the checks", "done"),
        ("Read", "/a/b.py", "failed"),
        ("Bash", "sleep 9 ls", "running"),
    ]


def test_a_stopped_session_runs_nothing(told: Any) -> None:
    """Rule: a call cut short is not shown as running for ever."""
    now = told(said("user", "x"), call("1", "Bash", command="ls"), status="idle")
    assert now["running"] is False and now["steps"][0]["state"] == "stopped"


def test_what_is_written_and_a_subagents_steps_stay_out(told: Any) -> None:
    """Rule: a file's content is never a step's text; a reminder does not begin a turn."""
    now = told(
        said("user", "x"),
        call("1", "Write", file_path="/a", content="SECRET"),
        call("2", "Other", payload="SECRET"),
        {**call("3", "Bash", command="inner"), "isSidechain": True},
        said("user", "reminder", isMeta=True),
    )
    assert [s["text"] for s in now["steps"]] == ["/a", ""]
    assert "SECRET" not in json.dumps(now)


def test_an_unknown_session_does_nothing(told: Any) -> None:
    assert activity.activity("99999999-2222-3333-4444-555555555555")["steps"] == []


def test_what_the_model_holds_goes_with_it_and_the_most_is_in_the_settings(told: Any) -> None:
    """Rule: the count follows the session as it works; a limit nobody states is not guessed."""
    answer = said("assistant", [])
    answer["message"] |= {"model": "big-1", "usage": {"input_tokens": 90}}
    answer["effort"] = "low"
    assert told(said("user", "x"), answer)["held"] == {
        "model": "big-1",
        "effort": "low",
        "tokens": 90,
        "window": None,
    }
    settings = {"modelSettings": {"big-1": {"autoCompactWindow": 1000}}}
    (paths.CLAUDE_HOME / "settings.json").write_text(json.dumps(settings))
    assert told(said("user", "x"), answer)["held"]["window"] == 1000
    assert "held" not in told(said("user", "x"))


def test_a_summarised_conversation_keeps_its_model_and_not_its_old_count(told: Any) -> None:
    """Rule: after a compaction the model is still known and the old count is not shown. It
    failed: what the compaction wrote pushed the last answer out of the end that was read."""
    answer = said("assistant", [])
    answer["message"] |= {"model": "big-1", "usage": {"input_tokens": 900}}
    filler = said("user", "x" * (noted.TAIL * 2))

    def summed(**left: int) -> dict[str, Any]:
        return {"type": "system", "subtype": "compact_boundary", "compactMetadata": left}

    held = told(said("user", "x"), answer, summed(), filler)["held"]
    assert (held["model"], held["tokens"]) == ("big-1", None)
    assert told(said("user", "x"), answer, summed(postTokens=50), filler)["held"]["tokens"] == 50
    assert told(said("user", "x"), summed(), answer)["held"]["tokens"] == 900
