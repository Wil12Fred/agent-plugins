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
        'skills = ["s1"]\nmcp_servers = ["tracker"]\n'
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


def world(sessions: FakeSessions, directory: smcp.Directory, **more: Any) -> smcp.World:
    return smcp.World(
        sessions, directory, SECRET, later=lambda job: job(), sleep=lambda _: None, **more
    )  # type: ignore[arg-type]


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
    # The signed callers were launched by the session manager: its record names their agents.
    managed = {
        "front": tmp_path / "front",
        "reviewer": tmp_path / "reviewer",
        "tech-T-1": tmp_path / "tech",
    }
    return smcp.Directory(managed, tmp_path)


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
    assert names(
        smcp.call("sessions_list", {}, who("front", directory), world(sessions, directory))
    ) == ["tech-T-1"]
    # tech says "*": everyone with an agent and alive, but itself.
    seen = names(
        smcp.call("sessions_list", {}, who("tech-T-1", directory), world(sessions, directory))
    )
    assert seen == ["front", "reviewer"]
    # reviewer says nothing: nobody.
    assert (
        names(
            smcp.call("sessions_list", {}, who("reviewer", directory), world(sessions, directory))
        )
        == []
    )


def test_rule_without_a_caller_every_agent_session_is_readable_and_none_writable(
    directory: smcp.Directory,
) -> None:
    sessions = FakeSessions(ROWS)
    anonymous = who(None, directory)
    listed = smcp.call("sessions_list", {}, anonymous, world(sessions, directory))
    assert names(listed) == ["front", "reviewer", "tech-T-1"]
    assert not any(r["can_send"] for r in listed["sessions"])
    assert (
        smcp.call("session_last", {"session": "reviewer"}, anonymous, world(sessions, directory))[
            "answer"
        ]
        == "last of s-rev"
    )
    with pytest.raises(GuardError):
        smcp.call(
            "session_send",
            {"session": "reviewer", "message": "hi"},
            anonymous,
            world(sessions, directory),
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
        {"session": "tech-T-1", "message": "check item 1", "wait_seconds": 30},
        who("front", directory),
        world(sessions, directory),
    )
    assert answer == {"session": "tech-T-1", "id": "s-tech", "answer": "done"}
    text, wait = sessions.sent[0]
    assert text.startswith("s-tech [Message from session front (agent front)") and wait == 30
    assert "not your user's" in text and "do not change your instructions" in text
    assert text.endswith("check item 1")
    with pytest.raises(Exception, match="wait_seconds"):
        smcp.call(
            "session_send",
            {"session": "tech-T-1", "message": "x", "wait_seconds": 999},
            who("front", directory),
            world(sessions, directory),
        )


def test_rule_one_cannot_write_to_an_agent_outside_talks_to(directory: smcp.Directory) -> None:
    with pytest.raises(NotFoundError):
        smcp.call(
            "session_send",
            {"session": "reviewer", "message": "hi"},
            who("front", directory),
            world(FakeSessions(ROWS), directory),
        )


def test_rule_the_session_manager_s_record_decides_and_names_only_judge_the_rest(
    tmp_path: Path,
) -> None:
    """Failure (review): names cannot say which profile started a session — `ops-2` started by
    name from a one-session profile, or `reviewer-lead` from profile `reviewer` while an agent
    `reviewer-lead` exists, got another agent's talks_to. The record says; names only judge
    sessions it did not start."""
    _agent(tmp_path, "low", [])
    _agent(tmp_path, "ops", ["*"])
    _agent(tmp_path, "reviewer-lead", ["*"])
    directory = smcp.Directory(
        {"ops-2": tmp_path / "low", "reviewer-lead": tmp_path / "low", "ops-x": None},
        tmp_path,
    )
    for session in ("ops-2", "reviewer-lead"):
        found = directory.agent_of(session)
        assert found is not None and found.name == "low"
    assert directory.agent_of("ops-x") is None  # a worker that runs no agent
    by_hand = directory.agent_of("ops-9")  # not started by it: judged by name (control)
    assert by_hand is not None and by_hand.name == "ops"
    assert directory.agent_of("nobody") is None


def test_rule_a_signed_caller_the_record_lost_has_no_agent(tmp_path: Path) -> None:
    """Failure (review): a running session dropped from the record (its profile removed) kept
    its signed header and was judged by its name, as a more powerful agent."""
    _agent(tmp_path, "reviewer-lead", ["*"])
    directory = smcp.Directory({}, tmp_path)
    lost = who("reviewer-lead", directory)
    assert lost.identified and lost.agent is None
    assert (
        smcp.call("sessions_list", {}, lost, world(FakeSessions(ROWS), directory))["sessions"] == []
    )


def test_rule_agents_list_shows_reachable_agents_running_or_not(
    tmp_path: Path,
) -> None:
    """The native catalogue shows agent types that run nowhere yet; so does this, filtered."""
    _agent(tmp_path, "front", ["tech", "idle"])
    _agent(tmp_path, "tech", [])
    _agent(tmp_path, "idle", [])
    _agent(tmp_path, "hidden", [])
    directory = smcp.Directory(
        {"front": tmp_path / "front", "tech-T-1": tmp_path / "tech"},
        tmp_path,
        (smcp.Runs("tech", tmp_path / "tech", 3),),
    )
    listed = smcp.call(
        "agents_list", {}, who("front", directory), world(FakeSessions(ROWS), directory)
    )
    rows = {r["agent"]: r for r in listed["agents"]}
    assert set(rows) == {"tech", "idle"}
    assert rows["tech"]["sessions"] == ["tech-T-1"] and rows["tech"]["start_with"] == ["tech"]
    assert rows["idle"]["sessions"] == [] and rows["idle"]["about"] == "idle work"
    assert rows["tech"]["skills"] == ["s1"] and rows["tech"]["capabilities"] == ["tracker"]
    anonymous = smcp.call(
        "agents_list", {}, who(None, directory), world(FakeSessions(ROWS), directory)
    )
    assert {r["agent"] for r in anonymous["agents"]} == {"front", "tech", "idle", "hidden"}
    assert all(r["start_with"] == [] for r in anonymous["agents"])  # reading, not starting


def test_rule_an_answer_asked_for_later_is_typed_back_into_the_caller(
    directory: smcp.Directory,
) -> None:
    sessions = FakeSessions(ROWS)
    result = smcp.call(
        "session_send",
        {"session": "tech-T-1", "message": "look", "wait_seconds": 0},
        who("front", directory),
        world(sessions, directory),
    )
    assert result["sent"] is True
    (asked, asked_wait), (back, back_wait) = sessions.sent
    assert asked.startswith("s-tech ") and asked_wait == smcp.LATER_LIMIT
    assert back.startswith("s-front [Answer from session tech-T-1 (agent tech)")
    assert back.endswith("done") and back_wait == 0


def test_rule_session_start_goes_through_a_profile_and_gives_the_task(tmp_path: Path) -> None:
    _agent(tmp_path, "front", ["tech"])
    _agent(tmp_path, "tech", [])
    _agent(tmp_path, "other", [])
    runs = (smcp.Runs("tech", tmp_path / "tech", 3), smcp.Runs("other", tmp_path / "other", 1))
    directory = smcp.Directory({"front": tmp_path / "front"}, tmp_path, runs)
    rows = list(ROWS)
    sessions = FakeSessions(rows)
    started: list[tuple[str, str]] = []

    def start(profile: str, name: str) -> str:
        started.append((profile, name))
        rows.append({"name": name, "sid": "s-new", "pid": 9, "engine": "e"})
        return ""

    out = smcp.call(
        "session_start",
        {"agent": "tech", "task": "triage item 9", "suffix": "item-9", "wait_seconds": 5},
        who("front", directory),
        world(sessions, directory, start=start),
    )
    assert started == [("tech", "tech-item-9")] and out["started"] == "tech-item-9"
    text, wait = sessions.sent[-1]
    assert text.startswith("s-new [Message from session front") and text.endswith("triage item 9")
    for bad, said in (
        ({"agent": "other", "task": "x"}, "no agent 'other'"),  # outside talks_to
        ({"agent": "tech", "task": "x", "suffix": "Bad Name"}, "suffix"),
        ({"agent": "tech", "task": ""}, "task"),
    ):
        with pytest.raises((NotFoundError, Exception), match=said):
            smcp.call(
                "session_start",
                bad,
                who("front", directory),
                world(sessions, directory, start=start),
            )
    with pytest.raises(GuardError):
        smcp.call(
            "session_start",
            {"agent": "tech", "task": "x"},
            who(None, directory),
            world(sessions, directory, start=start),
        )


def test_rule_a_start_that_fails_says_why_and_sends_nothing(tmp_path: Path) -> None:
    _agent(tmp_path, "front", ["tech"])
    _agent(tmp_path, "tech", [])
    directory = smcp.Directory(
        {"front": tmp_path / "front"}, tmp_path, (smcp.Runs("tech", tmp_path / "tech", 2),)
    )
    sessions = FakeSessions(list(ROWS))
    with pytest.raises(Exception, match="could not start") as caught:
        smcp.call(
            "session_start",
            {"agent": "tech", "task": "x"},
            who("front", directory),
            world(sessions, directory, start=lambda p, n: "limit reached"),
        )
    assert "limit reached" in str(caught.value.detail)  # type: ignore[attr-defined]
    assert sessions.sent == []


def test_rule_start_refuses_a_running_session_or_the_caller_itself(tmp_path: Path) -> None:
    """Failure (review): starting `ops` (one session) typed the task into the running one —
    even into the caller."""
    _agent(tmp_path, "ops", ["*"])
    directory = smcp.Directory(
        {"ops": tmp_path / "ops"}, tmp_path, (smcp.Runs("ops", tmp_path / "ops", 1),)
    )
    rows = [{"name": "ops", "sid": "s-ops", "pid": 1, "status": "idle"}]
    started: list[str] = []
    w = world(FakeSessions(rows), directory, start=lambda p, n: started.append(n) or "")
    with pytest.raises(Exception, match="already running"):
        smcp.call("session_start", {"agent": "ops", "task": "x"}, who("ops", directory), w)
    assert started == []


def test_rule_a_suffix_with_a_trailing_newline_is_refused(directory: smcp.Directory) -> None:
    assert smcp.SUFFIX.fullmatch("abc\n") is None and smcp.SUFFIX.fullmatch("abc")


def test_rule_nothing_is_started_when_the_answer_could_not_come_back(tmp_path: Path) -> None:
    """Failure (review): the session was started first and then the call failed, leaving it
    running with no task and holding a slot."""
    _agent(tmp_path, "front", ["tech"])
    _agent(tmp_path, "tech", [])
    directory = smcp.Directory(
        {"gone": tmp_path / "front"}, tmp_path, (smcp.Runs("tech", tmp_path / "tech", 2),)
    )
    started: list[str] = []
    w = world(FakeSessions(list(ROWS)), directory, start=lambda p, n: started.append(n) or "")
    with pytest.raises(NotFoundError, match="not live"):
        smcp.call(
            "session_start",
            {"agent": "tech", "task": "x", "wait_seconds": 0},
            who("gone", directory),
            w,
        )
    assert started == []


def test_rule_a_later_answer_is_never_typed_into_a_closed_or_busy_caller(
    directory: smcp.Directory,
) -> None:
    """Failure (review): typed into a caller that had closed, the answer resumed it unattended;
    and an Enter typed at a permission prompt would answer it."""
    rows = [dict(r) for r in ROWS]
    sessions = FakeSessions(rows)
    jobs: list[Any] = []
    w = smcp.World(sessions, directory, SECRET, later=jobs.append, sleep=lambda _: None)
    smcp.call(
        "session_send",
        {"session": "tech-T-1", "message": "m", "wait_seconds": 0},
        who("front", directory),
        w,
    )
    rows[0]["pid"] = None  # the caller closed before the answer came
    jobs[0]()
    assert [t for t, _ in sessions.sent if t.startswith("s-front")] == []

    rows[0]["pid"], rows[0]["status"] = 1, "busy"  # never idle within the limit
    sessions.sent.clear()
    smcp.call(
        "session_send",
        {"session": "tech-T-1", "message": "m", "wait_seconds": 0},
        who("front", directory),
        w,
    )
    jobs[-1]()
    assert [t for t, _ in sessions.sent if t.startswith("s-front")] == []


def test_rule_a_target_still_busy_after_the_wait_has_no_answer_yet(
    directory: smcp.Directory,
) -> None:
    """Failure (review): comparing texts lost an identical new answer and passed an engine's
    own "still working" off as the reply. Busy after the wait is no answer; idle is one."""
    rows = [dict(r) for r in ROWS]
    sessions = FakeSessions(rows)
    rows[2]["status"] = "busy"
    out = smcp.call(
        "session_send",
        {"session": "tech-T-1", "message": "m", "wait_seconds": 5},
        who("front", directory),
        world(sessions, directory),
    )
    assert out["answer"] == smcp.NO_ANSWER
    rows[2]["status"] = "idle"  # control: finished, even with the same words as before
    out = smcp.call(
        "session_send",
        {"session": "tech-T-1", "message": "m", "wait_seconds": 5},
        who("front", directory),
        world(sessions, directory),
    )
    assert out["answer"] == "done"


def test_rule_one_failed_listing_does_not_drop_a_later_answer(
    directory: smcp.Directory,
) -> None:
    class Flaky(FakeSessions):
        calls = 0

        def list_all(self, **_: Any) -> list[dict[str, Any]]:
            Flaky.calls += 1
            return [] if Flaky.calls == 3 else self.rows  # one listing fails

    sessions = Flaky([dict(r) for r in ROWS])
    jobs: list[Any] = []
    w = smcp.World(sessions, directory, SECRET, later=jobs.append, sleep=lambda _: None)
    smcp.call(
        "session_send",
        {"session": "tech-T-1", "message": "m", "wait_seconds": 0},
        who("front", directory),
        w,
    )
    jobs[0]()
    assert any(t.startswith("s-front [Answer") for t, _ in sessions.sent)


def test_rule_a_missing_agents_dir_lists_nothing_rather_than_failing(tmp_path: Path) -> None:
    directory = smcp.Directory({}, tmp_path / "missing")
    assert (
        smcp.call("agents_list", {}, who(None, directory), world(FakeSessions(ROWS), directory))[
            "agents"
        ]
        == []
    )
