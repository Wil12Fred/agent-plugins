"""A turn that outlives the wait: its message is kept up to date, then it is answered."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import CONTROL, HUMAN, TS, World
from test_conversation import SID, ours, said

from agent_sessions.ports import Turn


@pytest.fixture
def thread(world: World) -> World:
    world.chat.contexts[TS] = ours()
    return world


WHEN = "2026-12-03T19:46:21Z"


def run(text: str, turn: str = "t1") -> Turn:
    return Turn(turn, True, text, WHEN)


def done(text: str, turn: str = "t1") -> Turn:
    return Turn(turn, False, text, WHEN)


class Script:
    """What each read of the turn gives; the last one repeats."""

    def __init__(self, world: World, *turns: Any) -> None:
        self.turns, self.asked, self.engine = list(turns), [], world.engines[0]  # type: ignore[var-annotated]
        self.engine.pid = 7
        self.engine.turn = self.read  # type: ignore[attr-defined]

    def read(self, sid: str, turn: str = "") -> Turn | None:
        self.asked.append((sid, turn))
        found = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        if isinstance(found, Exception):
            raise found
        return found  # type: ignore[no-any-return]


def texts(world: World) -> list[str]:
    return [p["text"] for p in world.chat.posts]


def test_the_message_is_edited_with_each_progress_and_the_answer_is_new(thread: World) -> None:
    """Rule: the case reported. The answer is a new message, so it notifies; the one that was
    kept up to date goes away."""
    seq = [done("vieja", "t0"), run("uno"), run("uno"), run("dos"), done("listo")]
    script = Script(thread, *seq)
    thread.deliver(said("compila"))
    edits = thread.chat.edits
    assert [("uno" in e, "dos" in e) for e in edits] == [(True, False), (False, True)]
    assert "Último avance (" in edits[0] and "Se actualiza solo" in edits[0]
    assert texts(thread)[-1] == f"0a1b2c3d <@{HUMAN}> listo"
    assert thread.chat.posts[-1]["thread"] == TS and thread.chat.deleted == ["p2"]
    assert script.asked[2:] == [(SID, "t1")] * 3, "the turn that was followed, by name"


def test_an_engine_that_cannot_tell_is_left_as_it_was(thread: World) -> None:
    thread.deliver(said("compila"))
    assert len(thread.chat.posts) == 2 and not thread.chat.edits and not thread.chat.deleted


def test_a_turn_already_answered_is_not_answered_again(thread: World) -> None:
    """Rule: neither the one just delivered nor an older one is posted twice."""
    Script(thread, done("agent: compila", "t0"), done("agent: compila", "t1"))
    thread.deliver(said("compila"))
    assert len(thread.chat.posts) == 2
    Script(thread, done("vieja", "t1"))
    thread.deliver(said("0a1b2c3d", ts="1795564700.9"))
    assert "vieja" not in texts(thread)[-1]


def test_one_that_ended_just_after_the_wait_is_answered(thread: World) -> None:
    Script(thread, run("uno"), done("final"))
    thread.deliver(said("compila"))
    assert texts(thread)[-1].endswith(" final") and thread.chat.deleted == ["p2"]


def test_an_answer_that_cannot_be_posted_stays_in_the_message(
    thread: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    Script(thread, done("", "t0"), run("uno"), done("final"))
    post, count = thread.chat.post, [0]

    def broken(*args: Any, **how: Any) -> str:
        count[0] += 1
        if count[0] == 3:
            raise OSError("down")
        return post(*args, **how)

    monkeypatch.setattr(thread.chat, "post", broken)
    thread.deliver(said("compila"))
    assert thread.chat.edits[-1].endswith(" final") and thread.chat.deleted == []


def test_a_turn_that_ends_without_words_says_so(thread: World) -> None:
    Script(thread, done("", "t0"), run("uno"), done(""))
    thread.deliver(said("compila"))
    assert "sin mensaje final" in texts(thread)[-1]


def test_a_session_that_closes_stops_being_followed(thread: World) -> None:
    script = Script(thread, done("", "t0"), run("uno"))
    script.engine.pid = None
    thread.deliver(said("compila"))
    assert "se cerró" in thread.chat.edits[-1] and "uno" in thread.chat.edits[-1]
    assert thread.core.follower._newest == {}


def test_it_is_not_followed_for_ever(thread: World) -> None:
    Script(thread, done("", "t0"), run("uno"))
    thread.deliver(said("compila"))
    assert "Dejé de seguirla" in thread.chat.edits[-1]
    assert thread.core.follower._newest == {}


def test_one_bad_read_or_edit_does_not_end_it(
    thread: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    Script(thread, done("", "t0"), run("uno"), OSError("busy"), None, done("final"))
    monkeypatch.setattr(thread.chat, "edit", lambda *a, **k: 1 / 0)
    thread.deliver(said("compila"))
    assert texts(thread)[-1].endswith(" final")


def test_asking_again_in_the_thread_moves_the_updates_to_the_new_message(tmp_path: Path) -> None:
    """Rule: one message per session and thread is kept up to date, and one answer is posted."""
    from agent_sessions.following import Follower
    from agent_sessions.testing import FakeEngine, make_core

    core = make_core(engines=[FakeEngine("agent", sid=SID, pid=7)], channels=[])
    queue: list[Any] = []
    shown: list[str] = []
    f = Follower(core.sessions, lambda work, name: queue.append(work), lambda s: None)
    script = [run("uno"), run("uno"), run("dos"), done("final")]
    core.sessions.engines()[0].turn = lambda sid, turn="": (  # type: ignore[attr-defined]
        script.pop(0) if len(script) > 1 else script[0]
    )
    for name in ("viejo", "nuevo"):
        out = lambda text, n=name: shown.append(f"{n}: {text[:40]}")  # noqa: E731
        assert f.after("0a1b2c3d", None, "", "place", out, out)
    for work in queue:
        work()
    assert [s for s in shown if s.startswith("viejo") and "final" in s] == []
    assert shown[-1] == "nuevo: final"


def test_another_thread_of_the_same_session_is_followed_too(thread: World) -> None:
    """Rule: they run at the same time; neither silences the other."""
    f, queue, got = thread.core.follower, [], []  # type: ignore[var-annotated]
    f.start = lambda work, name: queue.append(work)
    script = Script(thread, run("uno"))
    for place in ("a", "b"):
        f.after(SID, None, "", place, lambda t: None, got.append)
    script.turns = [done("final")]
    for work in queue:
        work()
    assert got == ["final", "final"]


def test_the_control_channel_is_where_this_happens(thread: World) -> None:
    Script(thread, done("", "t0"), run("uno"), done("final"))
    thread.deliver(said("compila"))
    assert {p["channel"] for p in thread.chat.posts} == {CONTROL}
