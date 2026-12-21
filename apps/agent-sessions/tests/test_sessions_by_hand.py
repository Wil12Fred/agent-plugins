"""What a session a person opened may do: its owner's decision, whatever engine runs it."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from opscore.errors import GuardError, NotFoundError, ValidationError

from agent_sessions import opened_by
from agent_sessions import sessions_mcp as smcp

ME = "11111111-me"
OTHER = "22222222-other"


def row(sid: str, name: str = "", **more: Any) -> dict[str, Any]:
    return {"sid": sid, "name": name, "pid": 1, "engine": "one", "status": "idle", **more}


class Fake:
    """A session manager with two engines: `one` opens a terminal, `two` answers and exits."""

    def __init__(self, rows: list[dict[str, Any]], folder: Path) -> None:
        self.rows, self.folder = rows, folder
        self.sent: list[str] = []
        self.started: list[tuple[str, str, Path]] = []
        self.settings = SimpleNamespace(state_file=folder / "state.json")
        self.fails = ""

    def list_all(self, *, active_only: bool = False, **_: Any) -> list[dict[str, Any]]:
        return [r for r in self.rows if not active_only or r["pid"] or r["status"] == "busy"]

    def engines(self) -> list[Any]:
        return [SimpleNamespace(key="one"), SimpleNamespace(key="two")]

    def engine(self, key: str) -> Any:
        return next((e for e in self.engines() if e.key == key), None)

    def folders(self) -> list[dict[str, Any]]:
        return [{"path": str(self.folder), "engines": ["one", "two"]}]

    def last_response(self, sid: str) -> str:
        return f"last of {sid}"

    def dispatch(self, text: str, *, plain: bool = False, **_: Any) -> str:
        assert plain, "an agent's message asks for nothing about a channel"
        self.sent.append(text)
        return "done"

    def start(self, engine: Any, prompt: str, *, cwd: Path, plain: bool) -> Any:
        if self.fails:
            return None, self.fails, None
        self.started.append((engine.key, prompt, cwd))
        sid = f"3333333{len(self.started)}-new"
        by = opened_by.opener(prompt)
        self.rows.append(row(sid, parent=by, opener=by, engine=engine.key, project=str(cwd)))
        return sid, "a terminal", "its answer" if engine.key == "two" else None


@pytest.fixture
def sessions(tmp_path: Path) -> Fake:
    return Fake(
        [
            row(ME, "me", project=str(tmp_path)),
            row(OTHER, "other", engine="two"),
            row("44444444-w", "worker"),
            row("55555555-u", "", app="shop"),
        ],
        tmp_path,
    )


def world(sessions: Fake, **more: Any) -> smcp.World:
    directory = smcp.Directory({"worker": None})
    return smcp.World(
        sessions,  # type: ignore[arg-type]
        directory,
        None,
        later=lambda job: job(),
        sleep=lambda _: None,
        **more,
    )


def me(sessions: Fake, at: int = 0) -> smcp.Caller:
    return smcp.caller(None, None, smcp.Directory({"worker": None}), sessions.rows[at])


def test_rule_it_sees_every_live_session_but_itself_and_an_applications(sessions: Fake) -> None:
    listed = smcp.call("sessions_list", {}, me(sessions), world(sessions))["sessions"]
    assert [(r["session"], r["engine"], r["can_send"]) for r in listed] == [
        ("other", "two", True),
        ("worker", "one", True),
    ]


def test_rule_it_writes_to_another_engine_and_to_a_worker_and_says_who_it_is(
    sessions: Fake,
) -> None:
    for name in ("other", "worker"):
        out = smcp.call(
            "session_send", {"session": name, "message": "hi"}, me(sessions), world(sessions)
        )
        assert out["answer"] == "done"
    assert opened_by.opener(sessions.sent[0].split(" ", 1)[1]) == ""  # it was there before
    assert sessions.sent[0].startswith(
        f"{OTHER} [Message from session me (opened by hand, one, id 11111111, in "
    )


def test_rule_a_message_is_never_taken_for_an_order_to_the_session_manager(
    sessions: Fake,
) -> None:
    """`stop` or `close` alone is an order there; from an agent it is a word to deliver."""
    smcp.call(
        "session_send", {"session": "other", "message": "close"}, me(sessions), world(sessions)
    )
    assert sessions.sent[0].split(None, 1)[1].casefold() != "close"


def test_rule_a_worker_recognised_by_its_process_keeps_its_own_limits(sessions: Fake) -> None:
    """Leaving its signature out must not make a worker a person's session."""
    worker = me(sessions, 2)
    assert worker.identified and not worker.by_hand
    assert smcp.call("sessions_list", {}, worker, world(sessions))["sessions"] == []
    assert not me(sessions, 3).identified  # one that serves an application's users
    assert me(sessions).by_hand  # control


def test_rule_one_name_for_two_sessions_asks_which(sessions: Fake) -> None:
    sessions.rows.append(row("66666666-x", "other"))
    with pytest.raises(ValidationError, match="2 sessions"):
        smcp.call("session_last", {"session": "other"}, me(sessions), world(sessions))
    out = smcp.call("session_last", {"session": "66666666"}, me(sessions), world(sessions))
    assert out["answer"] == "last of 66666666-x"


def test_rule_a_later_answer_goes_to_the_caller_by_id_not_by_name(sessions: Fake) -> None:
    sessions.rows.insert(0, row("77777777-twin", "me"))
    smcp.call(
        "session_send",
        {"session": "other", "message": "hi", "wait_seconds": 0},
        me(sessions, 1),
        world(sessions),
    )
    assert sessions.sent[-1].startswith(f"{ME} [Answer from session other (two)")


@pytest.mark.parametrize(
    ("engine", "answer"), [("one", "last of 33333331-new"), ("two", "its answer")]
)
def test_rule_it_starts_a_session_of_any_engine_that_says_who_opened_it(
    sessions: Fake, engine: str, answer: str
) -> None:
    out = smcp.call(
        "session_start", {"engine": engine, "task": "look"}, me(sessions), world(sessions)
    )
    assert (out["id"], out["answer"]) == ("33333331-new", answer)
    assert sessions.started[0][2] == sessions.folder
    assert opened_by.opener(sessions.started[0][1]) == ME
    assert list(sessions.folder.iterdir()) == []


def test_rule_one_it_started_is_written_to_after_it_exits(sessions: Fake) -> None:
    """An engine that answers once and exits leaves a closed session; others' stay out."""
    smcp.call("session_start", {"engine": "two", "task": "look"}, me(sessions), world(sessions))
    sessions.rows[-1].update(pid=None, status="closed")
    sessions.rows[1].update(pid=None, status="closed")
    say = {"session": "33333331", "message": "and now?"}
    assert smcp.call("session_send", say, me(sessions), world(sessions))["answer"] == "done"
    with pytest.raises(NotFoundError):
        smcp.call("session_send", {**say, "session": "other"}, me(sessions), world(sessions))


def test_rule_starting_has_a_limit_and_does_not_multiply(sessions: Fake) -> None:
    ask = {"engine": "one", "task": "look"}
    for _ in range(smcp.OPEN_LIMIT):
        smcp.call("session_start", ask, me(sessions), world(sessions))
    with pytest.raises(GuardError, match="already have"):
        smcp.call("session_start", ask, me(sessions), world(sessions))
    started = me(sessions, -1)
    with pytest.raises(GuardError, match="another session started"):
        smcp.call("session_start", ask, started, world(sessions))
    assert len(sessions.started) == smcp.OPEN_LIMIT


def test_rule_starts_still_under_way_count(sessions: Fake) -> None:
    """One that answers and exits is not listed as its opener's until it ends."""
    opening = smcp.Opening()
    assert all(opening.take(ME, 0) for _ in range(smcp.OPEN_LIMIT))
    with pytest.raises(GuardError):
        smcp.call(
            "session_start",
            {"engine": "two", "task": "x"},
            me(sessions),
            world(sessions, opening=opening),
        )
    opening.done(ME)
    assert opening.take(ME, 0)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"engine": "three"}, "not one of"),
        ({"project": "/"}, "was not told to trust"),
        ({"project": "relative"}, "absolute path"),
        ({"agent": "worker"}, "by its engine"),
        ({"task": " "}, "task"),
    ],
)
def test_rule_a_start_that_cannot_go_well_is_refused_before_it_begins(
    sessions: Fake, change: dict[str, str], said: str
) -> None:
    with pytest.raises(ValidationError, match=said):
        smcp.call(
            "session_start", {"engine": "one", "task": "x", **change}, me(sessions), world(sessions)
        )
    assert sessions.started == []


def test_rule_a_start_that_fails_says_why_and_frees_its_place(sessions: Fake) -> None:
    sessions.fails = "no terminal here"
    opening = smcp.Opening()
    for _ in range(smcp.OPEN_LIMIT + 1):
        with pytest.raises(ValidationError) as caught:
            smcp.call(
                "session_start",
                {"engine": "one", "task": "x"},
                me(sessions),
                world(sessions, opening=opening),
            )
        assert "no terminal here" in str(caught.value.detail)


def test_rule_an_answer_slower_than_the_wait_is_typed_back(sessions: Fake) -> None:
    """The id of one that answers and exits is known only at its end: it must not be lost."""
    jobs: list[Any] = []
    w = world(sessions)
    w.later = jobs.append
    out = smcp.call(
        "session_start", {"engine": "two", "task": "x", "wait_seconds": 1}, me(sessions), w
    )
    assert "comes later" in out["answer"] and sessions.sent == []
    jobs[0]()
    assert sessions.sent == [
        s for s in sessions.sent if s.startswith(f"{ME} [Answer from session 33333331 (two)")
    ]
    assert len(sessions.sent) == 1 and sessions.sent[0].endswith("its answer")


def test_rule_without_a_known_caller_nothing_is_written_or_started(sessions: Fake) -> None:
    nobody = smcp.Caller(None, None)
    for name, ask in (
        ("session_start", {"engine": "one", "task": "x"}),
        ("session_send", {"session": "worker", "message": "x"}),
    ):
        with pytest.raises((GuardError, NotFoundError)):
            smcp.call(name, ask, nobody, world(sessions))
    assert sessions.sent == [] and sessions.started == []


def test_rule_a_session_nobody_named_is_called_by_its_id(sessions: Fake) -> None:
    """Failure (first run across engines): its whole first prompt was shown as its name, in the
    list and to the session it wrote to."""
    sessions.rows[0].update(name="do this a…", title="do this and that")
    assert me(sessions).session == "11111111"
    assert me(sessions, 1).session == "other"  # control: one that has a name


def test_rule_a_subagent_is_neither_listed_nor_counted(sessions: Fake) -> None:
    """Failure (first run across engines): an engine names the parent of its subagents as a
    started session's is, so another session's subagents were offered to be written to."""
    sessions.rows += [row(f"8888888{n}-sub", parent=ME) for n in range(smcp.OPEN_LIMIT)]
    listed = smcp.call("sessions_list", {}, me(sessions), world(sessions))["sessions"]
    assert [r["session"] for r in listed] == ["other", "worker"]
    out = smcp.call("session_start", {"engine": "one", "task": "x"}, me(sessions), world(sessions))
    assert out["id"]  # they take none of its places
    listed = smcp.call("sessions_list", {}, me(sessions), world(sessions))["sessions"]
    assert out["id"] in [r["id"] for r in listed]  # control: one it started is listed
