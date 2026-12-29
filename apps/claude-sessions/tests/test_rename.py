"""A session is named where Claude Code itself will show it."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import pytest

from claude_sessions import archive, listing, live, paths, rename

SID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def did(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    folder = paths.PROJECTS / "-home-u-demo"
    folder.mkdir(parents=True)
    (folder / f"{SID}.jsonl").write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": "hola"}}) + "\n"
    )
    done: list[str] = []

    def run(argv: list[str], env: dict[str, str]) -> Any:
        done.append(" ".join(argv[2:]))
        return subprocess.CompletedProcess(argv, 0, '{"ok":true}\n', "")

    def typed(pid: int, text: str, **_: Any) -> tuple[bool, str]:
        done.append(f"{pid}: {text}")
        return True, "ok"

    monkeypatch.setattr(archive, "_run", run)
    monkeypatch.setattr(live, "send_live", typed)
    monkeypatch.setenv("CLAUDE_SESSIONS_NODE_BINARY", sys.executable)
    return done


def test_a_closed_one_through_the_sdk_an_open_one_in_its_terminal(
    did: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: an open session writes its own name again, over one written behind its back."""
    monkeypatch.setattr(live, "agents", list)
    assert rename.rename_session(SID, "Pagos nuevos")[0] is True
    mine = {"sessionId": SID, "pid": 7, "name": "a"}
    monkeypatch.setattr(live, "agents", lambda: [mine, {"sessionId": "x", "pid": 8, "name": "b"}])
    assert rename.rename_session(SID, "Otro")[0] is True
    assert did == [f"rename {SID} Pagos nuevos", "7: /rename Otro"]


def test_one_that_shares_its_name_is_not_renamed(
    did: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: /rename reaches every open session of the same name."""
    both = [{"sessionId": s, "pid": 7, "name": "a"} for s in (SID, "x")]
    monkeypatch.setattr(live, "agents", lambda: both)
    assert rename.rename_session(SID, "Otro")[0] is False
    assert did == []


def test_the_name_of_a_closed_session_is_listed(
    did: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "agents", list)
    assert [r["name"] for r in listing.list_sessions(all_projects=True)] == [""]
    with (paths.PROJECTS / "-home-u-demo" / f"{SID}.jsonl").open("a") as out:
        for name in ("Uno", "Dos"):
            out.write(json.dumps({"type": "custom-title", "customTitle": name}) + "\n")
    assert [r["name"] for r in listing.list_sessions(all_projects=True)] == ["Dos"]


def test_an_open_session_lists_its_saved_name(
    did: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a live alias cannot override the name saved by Claude's rename command."""
    agent = {"sessionId": SID, "kind": "interactive", "name": "demo-83", "cwd": "/home/u/demo"}
    monkeypatch.setattr(live, "agents", lambda: [agent])
    assert [row["name"] for row in listing.list_sessions(all_projects=True)] == ["demo-83"]
    with (paths.PROJECTS / "-home-u-demo" / f"{SID}.jsonl").open("a") as out:
        out.write(json.dumps({"type": "custom-title", "customTitle": "Lessons"}) + "\n")
    assert [row["name"] for row in listing.list_sessions(all_projects=True)] == ["Lessons"]


def test_an_unknown_one_says_so(did: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "agents", list)
    assert rename.rename_session("99999999-2222-3333-4444-555555555555", "n")[0] is False
    assert did == []
