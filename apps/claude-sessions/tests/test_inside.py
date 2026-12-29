"""What runs inside a session: which there are, how each stands, and what one is doing."""

from __future__ import annotations

import json
import mmap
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


def task_stop(task: str, task_type: str = "local_bash") -> dict[str, Any]:
    return {
        "type": "user",
        "timestamp": AT,
        "message": {"role": "user", "content": []},
        "toolUseResult": {
            "message": f"Successfully stopped task: {task} (command)",
            "task_id": task,
            "task_type": task_type,
            "command": "sleep 9",
        },
    }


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


def test_task_stop_ends_command_without_notification(told: Any, tasks: Path) -> None:
    """Rule: TaskStop's structured result ends its command even when Claude writes no notification;
    the screenshot failure was a stopped command left forever under Running."""
    told(
        call("c", command="sleep 9"),
        left("c", "task1", str(tasks / "task1")),
        task_stop("task1"),
    )
    assert states() == {"task1": "stopped"}
    assert inside.running(SID) is None


def test_task_stop_result_ends_a_subagent_without_a_task_notification(told: Any) -> None:
    """Rule: a stopped subagent is not counted as running when its TaskStop result is its only
    end record; the same structured result covers local_agent as local_bash."""
    folder = told(task_stop("agent1", "local_agent"))
    file = folder / "agent-agent1.jsonl"
    file.write_text(json.dumps({"type": "assistant", "message": {"content": []}}))
    file.with_suffix(".meta.json").write_text(json.dumps({"description": "Worker"}))
    assert states() == {"agent1": "stopped"}
    assert inside.running(SID) is None


def test_a_command_without_a_stop_result_stays_running(told: Any, tasks: Path) -> None:
    """Rule: the TaskStop fix must not hide a genuinely running command."""
    told(call("c", command="sleep 9"), left("c", "task1", str(tasks / "task1")))
    assert states() == {"task1": "running"}
    assert inside.running(SID) == {"agents": 0, "commands": 1}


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


def test_the_list_says_how_many_go_on_in_a_live_session_and_only_those(
    told: Any, tasks: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the list says what still runs in a session, as its screen does; one that ended is
    not counted. Measured on 2026-12-24: study-tutor ran 4 subagents and 3 commands while its
    row said nothing of them. The control: the same transcript with its process gone says none."""
    from claude_sessions import listing

    records = [r for k in ("t1", "t2") for r in (call(k, command=k), left(k, k, str(tasks / k)))]
    told(*records, notice("t1", "completed"))
    assert inside.running(SID) == {"agents": 0, "commands": 1}
    agent = {"sessionId": SID, "status": "idle", "pid": 4242, "kind": "interactive", "cwd": "/w"}
    monkeypatch.setattr(live, "agents", lambda: [{**agent, "startedAt": 1}])
    [row] = listing.list_sessions(all_projects=True, include_closed=False)
    assert row["running"] == {"agents": 0, "commands": 1}
    told(*records, notice("t1", "completed"), notice("t2", "completed"))
    [row] = listing.list_sessions(all_projects=True, include_closed=False)
    assert row["running"] is None
    told(*records, began=None)
    monkeypatch.setattr(live, "agents", lambda: [])
    assert inside.running(SID) is None
    assert [r["running"] for r in listing.list_sessions(all_projects=True)] == [None]


def test_counting_reads_only_what_was_written_since_its_process_began(
    told: Any, tasks: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the count agrees with the full look, also in a long transcript of which only the
    end is read; what was left before its process began is not counted, and what began since is,
    until it ends. Measured on 2026-12-24: reading ten live transcripts whole took 1.06 s and
    added that to every list; from where their processes began, 0.16 s."""
    old = "2025-06-01T00:00:00.000Z"
    filler = [
        {
            "type": "assistant",
            "timestamp": old,
            "message": {"content": [{"type": "text"}]},
            "x": "y" * 900,
        }
        for _ in range(600)
    ]
    lately = [{**r, "timestamp": AT} for r in filler]
    before = [{**r, "timestamp": old} for r in (call("a", command="a"), left("a", "ta", ""))]
    now = [r for k in ("b", "c") for r in (call(k, command=k), left(k, "t" + k, str(tasks / k)))]
    told(*filler, *before, *filler, *now, *lately, notice("tc", "completed"))
    assert states() == {"ta": "stopped", "tb": "running", "tc": "done"}
    looked: list[int] = []
    real = inside._from
    monkeypatch.setattr(
        inside, "_from", lambda m, since: looked.append(real(m, since)) or looked[-1]
    )
    assert inside.running(SID) == {"agents": 0, "commands": 1}
    assert looked and looked[0] > 0  # it began past what was written before
    # And it does skip: it begins after what was written before, and no later than what began.
    path = paths.PROJECTS / "-w" / f"{SID}.jsonl"
    whole = path.read_bytes()
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as m:
        first = inside._from(m, BEGAN - 60)
    assert whole.index(b'"tb"') - (1 << 17) < first <= whole.index(b'"command": "b"')
    told(
        *filler, *before, *filler, *now, *lately, notice("tc", "completed"), notice("tb", "failed")
    )
    assert inside.running(SID) is None
