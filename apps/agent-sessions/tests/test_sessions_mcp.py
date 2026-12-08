"""Sessions talking to sessions: the caller is proven, and its agent's talks_to decides."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from opscore.errors import GuardError, NotFoundError

from agent_sessions import caller as caller_mod
from agent_sessions import sessions_mcp as smcp

SECRET = b"machine-key"


def _agent(root: Path, name: str, talks_to: list[str]) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    quoted = ", ".join(f'"{t}"' for t in talks_to)
    (folder / "agent.toml").write_text(
        f'name = "{name}"\ndescription = "{name} work"\ntalks_to = [{quoted}]\n'
    )
    (folder / "prompt.md").write_text("p")


class FakeSessions:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.sent: list[tuple[str, int | None]] = []

    def list_all(self, **_: Any) -> list[dict[str, Any]]:
        return self.rows

    def last_response(self, sid: str) -> str:
        return f"last of {sid}"

    def dispatch(self, text: str, *, wait: int | None = None, **_: Any) -> str:
        self.sent.append((text, wait))
        return "done"


ROWS = [
    {"name": "front", "sid": "s-front", "pid": 1, "engine": "e", "status": "idle"},
    {"name": "reviewer", "sid": "s-rev", "pid": 2, "engine": "e", "status": "busy"},
    {"name": "tech-T-1", "sid": "s-tech", "pid": 3, "engine": "e", "status": "idle"},
    {"name": "loose", "sid": "s-loose", "pid": 4, "engine": "e"},  # no agent: never listed
    {"name": "tech-T-2", "sid": "s-closed", "pid": None, "engine": "e"},  # not live
]


@pytest.fixture
def directory(tmp_path: Path) -> smcp.Directory:
    _agent(tmp_path, "front", ["tech"])
    _agent(tmp_path, "reviewer", [])
    _agent(tmp_path, "tech", ["*"])
    return smcp.Directory({}, tmp_path)


def who(session: str | None, directory: smcp.Directory) -> smcp.Caller:
    header = caller_mod.sign(SECRET, session) if session else None
    return smcp.caller(header, SECRET, directory)


def names(result: dict[str, Any]) -> list[str]:
    return [r["session"] for r in result["sessions"]]


def test_rule_a_signature_proves_a_name_and_a_forgery_proves_nothing() -> None:
    signed = caller_mod.sign(SECRET, "front")
    assert caller_mod.verify(SECRET, signed) == "front"
    assert caller_mod.verify(SECRET, "front.deadbeef") is None
    assert caller_mod.verify(b"other-key", signed) is None
    assert caller_mod.verify(None, signed) is None
    assert caller_mod.verify(SECRET, None) is None


def test_rule_the_key_is_private_and_made_once(tmp_path: Path) -> None:
    path = caller_mod.key_path(tmp_path / "state.json")
    assert caller_mod.key(path, create=False) is None
    made = caller_mod.key(path, create=True)
    assert made and caller_mod.key(path, create=True) == made
    assert path.stat().st_mode & 0o777 == 0o600


def test_rule_a_caller_sees_only_the_agents_its_talks_to_names(
    directory: smcp.Directory,
) -> None:
    """front may talk to tech: it sees tech's live session, not reviewer, not itself."""
    sessions = FakeSessions(ROWS)
    assert names(smcp.call("sessions_list", {}, who("front", directory), sessions, directory)) == [
        "tech-T-1"
    ]
    # tech says "*": everyone with an agent and alive, but itself.
    seen = names(smcp.call("sessions_list", {}, who("tech-T-1", directory), sessions, directory))
    assert seen == ["front", "reviewer"]
    # reviewer says nothing: nobody.
    assert (
        names(smcp.call("sessions_list", {}, who("reviewer", directory), sessions, directory)) == []
    )


def test_rule_without_a_caller_every_agent_session_is_readable_and_none_writable(
    directory: smcp.Directory,
) -> None:
    sessions = FakeSessions(ROWS)
    anonymous = who(None, directory)
    listed = smcp.call("sessions_list", {}, anonymous, sessions, directory)
    assert names(listed) == ["front", "reviewer", "tech-T-1"]
    assert not any(r["can_send"] for r in listed["sessions"])
    assert (
        smcp.call("session_last", {"session": "reviewer"}, anonymous, sessions, directory)["answer"]
        == "last of s-rev"
    )
    with pytest.raises(GuardError):
        smcp.call(
            "session_send", {"session": "reviewer", "message": "hi"}, anonymous, sessions, directory
        )
    assert sessions.sent == []


def test_rule_a_forged_header_is_no_caller(directory: smcp.Directory) -> None:
    forged = smcp.caller("tech-T-1.0000", SECRET, directory)
    assert not forged.identified


def test_rule_a_message_is_signed_with_the_sender_and_waits_within_the_limit(
    directory: smcp.Directory,
) -> None:
    sessions = FakeSessions(ROWS)
    answer = smcp.call(
        "session_send",
        {"session": "tech-T-1", "message": "check SP-1", "wait_seconds": 30},
        who("front", directory),
        sessions,
        directory,
    )
    assert answer == {"session": "tech-T-1", "answer": "done"}
    text, wait = sessions.sent[0]
    assert text.startswith("s-tech [from session front (agent front)]") and wait == 30
    with pytest.raises(Exception, match="wait_seconds"):
        smcp.call(
            "session_send",
            {"session": "tech-T-1", "message": "x", "wait_seconds": 999},
            who("front", directory),
            sessions,
            directory,
        )


def test_rule_one_cannot_write_to_an_agent_outside_talks_to(directory: smcp.Directory) -> None:
    with pytest.raises(NotFoundError):
        smcp.call(
            "session_send",
            {"session": "reviewer", "message": "hi"},
            who("front", directory),
            FakeSessions(ROWS),
            directory,
        )


def test_rule_a_profile_s_agent_wins_over_the_name(tmp_path: Path) -> None:
    _agent(tmp_path, "tech", [])
    _agent(tmp_path, "front", [])
    directory = smcp.Directory({"front": (3, tmp_path / "tech")}, tmp_path)
    found = directory.agent_of("front-1")
    assert found is not None and found.name == "tech"
    assert directory.agent_of("nobody") is None


def test_rule_only_a_profile_of_several_owns_dashed_names(tmp_path: Path) -> None:
    """Failure (review): `ops-x`, a route's own worker, got profile `ops`'s agent. A profile of
    one session names it exactly; and an exact agents_dir name beats a prefix."""
    _agent(tmp_path, "ops", [])
    _agent(tmp_path, "ops-readonly", [])
    single = smcp.Directory({"ops": (1, tmp_path / "ops")}, None)
    assert single.agent_of("ops-x") is None
    named = smcp.Directory({"ops": (3, tmp_path / "ops")}, tmp_path)
    agent = named.agent_of("ops-readonly")
    assert agent is not None and agent.name == "ops-readonly"


def test_rule_an_empty_key_left_by_a_crash_is_replaced(tmp_path: Path) -> None:
    """Failure (review): a process that died after creating the file left it empty, and every
    routes load with `identify` failed until someone deleted it."""
    path = caller_mod.key_path(tmp_path / "state.json")
    path.write_bytes(b"")
    made = caller_mod.key(path, create=True)
    assert made and path.read_bytes().strip() == made
    assert not list(tmp_path.glob(".caller.*"))  # no temporary file left behind
