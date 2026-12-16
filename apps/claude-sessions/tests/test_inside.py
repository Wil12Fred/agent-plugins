"""What runs inside a session: which there are, how each stands, and what one is doing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from claude_sessions import activity, inside, live, paths

SID = "aaaaaaaa-1111-2222-3333-444444444444"
AT = "2026-01-02T03:04:05.000Z"
BEGAN = 1_767_323_045.0  # AT


def call(key: str, **given: Any) -> dict[str, Any]:
    block = {"type": "tool_use", "id": key, "name": "Bash", "input": given}
    return {"type": "assistant", "timestamp": AT, "message": {"content": [block]}}


def left(key: str, task: str, output: str) -> dict[str, Any]:
    """The answer to a call whose command went on in the background."""
    return {
        "type": "user",
        "timestamp": AT,
        "message": {"content": [{"type": "tool_result", "tool_use_id": key, "content": "x"}]},
        "toolUseResult": {"backgroundTaskId": task, "backgroundOutputPath": output},
    }


def notice(task: str, status: str, kind: str = "queue-operation") -> dict[str, Any]:
    text = f"<task-notification>\n<task-id>{task}</task-id>\n<status>{status}</status>"
    return {"type": kind, "content": text, "message": {"content": text}}


@pytest.fixture
def tasks(tmp_path: Path) -> Path:
    folder = tmp_path / "tasks"
    folder.mkdir()
    return folder


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> Any:
    folder = paths.PROJECTS / "-w"
    (folder / SID / "subagents").mkdir(parents=True)

    def write(*records: dict[str, Any], began: float | None = BEGAN - 60) -> Path:
        (folder / f"{SID}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
        files = [] if began is None else [{"sessionId": SID, "startedAt": began * 1000}]
        monkeypatch.setattr(live, "session_files", lambda: files)
        return folder / SID / "subagents"

    return write


def states() -> dict[str, str]:
    return {row["id"]: row["state"] for row in inside.inside(SID)}


def test_a_command_runs_until_its_notice_says_how_it_ended(told: Any, tasks: Path) -> None:
    """Rule: each end has its word, and one with no notice goes on. A notice that somebody only
    quotes is not one: a session that reads about another's would show its own as ended."""
    keys = ("task1", "task2", "task3", "task4")
    records = [r for k in keys for r in (call(k, command=k), left(k, k, str(tasks / k)))]
    ends = [notice("task1", "completed"), notice("task2", "failed"), notice("task3", "killed")]
    told(*records, *ends, notice("task4", "completed", kind="user"))
    assert states() == {"task1": "done", "task2": "failed", "task3": "stopped", "task4": "running"}
    assert inside.inside(SID)[0]["id"] == "task4"  # what runs comes first


@pytest.mark.parametrize("began", [None, BEGAN + 60])
def test_what_its_process_left_behind_is_stopped(told: Any, began: float | None) -> None:
    """Rule: closed, or closed and opened again since, the command is not running."""
    told(call("c", command="sleep 9"), left("c", "task1", ""), began=began)
    assert states() == {"task1": "stopped"}


def test_a_command_is_named_by_its_description_and_shows_the_end_of_its_output(
    told: Any, tasks: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tasks / "task1.output"
    out.write_text("first line\n10%\r90%\r\n\x1b[32mok\x1b[0m\n")
    told(call("c", command="make check", description="Run it"), left("c", "task1", str(out)))
    one = inside.look(SID, "task1")
    assert one and (one["name"], one["about"]) == ("Run it", "make check")
    assert one["output"] == "first line\n90%\nok\n"
    monkeypatch.setattr(inside, "OUTPUT_BYTES", 14)
    assert (inside.look(SID, "task1") or {})["output"] == "ok\n"


def test_only_the_commands_own_output_file_is_opened(told: Any, tasks: Path) -> None:
    """Rule: the path comes from a transcript: it must not be a way to read any other file."""
    secret = tasks / "secret.output"
    secret.write_text("secret")
    (tasks / "task2.output").symlink_to(secret)
    for key, path in (("task1", secret), ("task2", tasks / "task2.output")):
        told(call("c", command="x"), left("c", key, str(path)))
        assert (inside.look(SID, key) or {})["output"] == ""
    assert inside.look(SID, "nothere") is None
    assert inside.look(SID, "../../x") is None


def test_a_subagent_says_its_task_and_its_steps_and_the_session_does_not(told: Any) -> None:
    """Rule: they are seen inside, whole; the session's own steps stay its own."""
    folder = told()
    report = "r" * 5000
    said = {"type": "text", "text": report}
    back = {"type": "tool_use", "id": "b", "name": "SubagentHandback", "input": {"message": "end"}}
    tool = {"type": "tool_use", "id": "t", "name": "Read", "input": {"file_path": "a.py"}}
    lines = [
        {"type": "user", "isSidechain": True, "message": {"content": "look"}},
        {"type": "assistant", "isSidechain": True, "message": {"content": [tool, said, back]}},
    ]
    file = folder / "agent-abcd1234.jsonl"
    file.write_text("".join(json.dumps(r) + "\n" for r in lines))
    meta = file.with_suffix(".meta.json")
    meta.write_text(json.dumps({"description": "Find it", "agentType": "Explore"}))
    [row] = inside.inside(SID)
    assert (row["kind"], row["name"], row["state"]) == ("agent", "Find it", "running")
    one = inside.look(SID, "abcd1234")
    assert one and [s["text"] for s in one["steps"]] == ["a.py", report, "end"]
    assert activity.newest_turn(file)[1] == []
    meta.write_text(json.dumps({"finished": True}))
    assert states() == {"abcd1234": "done"}
    meta.write_text("{")
    assert inside.inside(SID)[0]["name"] == "Subagent"
