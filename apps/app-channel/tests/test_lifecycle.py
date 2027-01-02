"""none -> live -> dormant -> live, per key, with a clock the test moves (no waiting)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from agent_sessions import routes
from agent_sessions.testing import FakeConversant
from conftest import Clock, World, profile_toml
from opscore.errors import ConfigError

from app_channel.lifecycle import Channel, ChannelError, Pool
from app_channel.store import DORMANT, LIVE, NONE, Store


def say(pool: Pool, key: str, text: str = "hello", context: Any = None) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    ticket = pool.begin(key)
    pool.run(ticket, text, context, lambda n, d: events.append((n, d)))
    return events


def states(pool: Pool) -> dict[str, str]:
    return {row["key"]: row["state"] for row in pool.rows()}


def test_a_key_that_never_writes_has_no_session(world: World) -> None:
    """Rule: presence alone creates nothing; a message does. Control: after one, it is live."""
    pool = world.channel.pool("tutor")
    assert pool.presence("u1", True) == NONE
    assert pool.rows() == [] and world.talker.exchanges == []
    say(pool, "u1")
    assert states(pool) == {"u1": LIVE}


def test_writing_keys_get_sessions_and_at_most_instances_are_live(world: World) -> None:
    """Rule: three writing keys, three sessions; with instances = 2 the least recently
    written live one goes dormant (evicted) to make room."""
    pool = world.channel.pool("tutor")
    for key in ("u1", "u2", "u3"):
        say(pool, key)
        world.clock.advance(1)
    assert states(pool) == {"u1": DORMANT, "u2": LIVE, "u3": LIVE}
    assert {r["key"]: r["reason"] for r in pool.rows()}["u1"] == "evicted"
    world.clock.advance(1)
    say(pool, "u2")  # u2 now written most recently
    say(pool, "u1")
    assert states(pool) == {"u1": LIVE, "u2": LIVE, "u3": DORMANT}


def test_the_offline_timer_makes_it_dormant_and_the_heartbeat_holds_it_off(world: World) -> None:
    """Rule: no presence for archive_offline_after (10m) archives. Control: a heartbeat
    every few minutes keeps it live, up to the idle timer."""
    pool = world.channel.pool("tutor")
    say(pool, "away")
    say(pool, "here")
    for _ in range(3):
        world.clock.advance(4 * 60)
        assert pool.presence("here", True) == LIVE
    assert states(pool) == {"away": DORMANT, "here": LIVE}
    assert {r["key"]: r["reason"] for r in pool.rows()}["away"] == "offline"


def test_presence_offline_starts_the_timer_at_once(world: World) -> None:
    pool = world.channel.pool("tutor")
    say(pool, "u1")
    world.clock.advance(5 * 60)
    assert pool.presence("u1", False) == LIVE
    world.clock.advance(10 * 60 - 1)
    assert states(pool) == {"u1": LIVE}
    world.clock.advance(1)
    assert states(pool) == {"u1": DORMANT}


def test_the_idle_timer_makes_it_dormant_a_user_online_but_silent(world: World) -> None:
    """Rule: online, heartbeating, no message for archive_idle_after (30m): dormant."""
    pool = world.channel.pool("tutor")
    say(pool, "u1")
    for _ in range(6):
        world.clock.advance(5 * 60)
        pool.presence("u1", True)
    assert states(pool) == {"u1": DORMANT}
    assert pool.rows()[0]["reason"] == "idle"


def test_the_next_message_resumes_the_same_conversation(world: World) -> None:
    """Rule: dormant keeps the record; the next message is resumed with it, the session id
    unchanged, ``start.resumed`` true. Control: the first message was not resumed."""
    pool = world.channel.pool("tutor")
    first = say(pool, "u1")
    world.clock.advance(31 * 60)
    assert states(pool) == {"u1": DORMANT}
    second = say(pool, "u1", "again")
    assert first[0][1]["resumed"] is False and second[0][1]["resumed"] is True
    assert first[0][1]["session_id"] == second[0][1]["session_id"]
    _, record, exchange = world.talker.exchanges[-1]
    assert record["sid"] == first[0][1]["session_id"]
    assert exchange.history is None  # nobody said
    assert states(pool) == {"u1": LIVE}


def test_the_state_survives_a_restart(world: World) -> None:
    pool = world.channel.pool("tutor")
    say(pool, "u1")
    again = Pool(pool.profile, Store(world.state / "tutor"), world.clock)
    assert again.store.get("u1") is not None and again.store.get("u1").record  # type: ignore[union-attr]


def test_every_done_validates_and_a_mismatch_is_an_error(world: World) -> None:
    """Rule: done.output validates against output_schema; an answer that does not is
    ``error schema_mismatch`` (retryable), never ``done``. Control: a valid one is done."""
    pool = world.channel.pool("tutor")
    ok = say(pool, "u1")
    assert [n for n, _ in ok if n != "activity"] == ["start", "json.delta", "done"]
    assert ok[-1][1]["output"] == {"reply": "hello"}
    world.talker.reply = lambda spec, record, exchange: {"reply": 3}
    bad = say(pool, "u1")
    assert bad[-1][0] == "error"
    assert bad[-1][1]["code"] == "schema_mismatch" and bad[-1][1]["retryable"] is True
    assert "done" not in [n for n, _ in bad]


def test_an_engine_error_and_an_engine_crash_are_errors_after_start(world: World) -> None:
    """Rule: ``start`` comes first, exactly once, then one ``error``; the key is free after."""
    pool = world.channel.pool("tutor")
    world.talker.error = ("unreachable", "down", True)
    found = say(pool, "u1")
    found = [(n, d) for n, d in found if n != "activity"]
    assert [n for n, _ in found] == ["start", "error"] and found[1][1]["code"] == "unreachable"
    world.talker.error = None

    def crash(*_: Any) -> Any:
        raise RuntimeError("boom")

    world.talker.reply = crash
    found = [(n, d) for n, d in say(pool, "u1") if n != "activity"]
    assert [n for n, _ in found] == ["start", "error"] and found[1][1]["code"] == "upstream"
    assert pool.busy == set()


def test_one_turn_at_a_time_and_none_dormant_mid_turn(world: World) -> None:
    """Rule: a key mid-turn refuses a second message (409 busy), is not dormant by its
    timers, and is not evicted; when every live session is mid-turn a new key gets 429."""
    pool = world.channel.pool("tutor")
    release = threading.Event()
    inside = threading.Barrier(3)

    def hold() -> None:
        inside.wait()
        release.wait(5)

    world.talker.gate = hold
    threads = [threading.Thread(target=say, args=(pool, key)) for key in ("u1", "u2")]
    for thread in threads:
        thread.start()
    inside.wait()
    with pytest.raises(ChannelError) as busy:
        pool.begin("u1")
    assert (busy.value.code, busy.value.status) == ("busy", 409)
    world.clock.advance(3600)
    assert states(pool) == {"u1": LIVE, "u2": LIVE}
    with pytest.raises(ChannelError) as full:
        pool.begin("u3")
    assert (full.value.code, full.value.status, full.value.retryable) == ("capacity", 429, True)
    release.set()
    for thread in threads:
        thread.join(5)
    world.talker.gate = lambda: None
    say(pool, "u3")
    assert sorted(states(pool).values()) == [DORMANT, DORMANT, LIVE]


def test_forget_drops_the_key_and_its_conversation(world: World) -> None:
    pool = world.channel.pool("tutor")
    say(pool, "u1")
    home = pool.store.home("u1")
    home.mkdir(parents=True, exist_ok=True)
    (home / "history.json").write_text("{}")
    assert pool.forget("u1") == (True, []) and not home.exists()
    assert len(world.talker.deleted) == 1
    assert pool.rows() == [] and pool.forget("u1") == (False, [])
    say(pool, "u1")
    assert world.talker.exchanges[-1][1] == {}


def test_what_could_not_be_deleted_is_not_forgotten(world: World) -> None:
    """Rule: without its entry nobody could ask again, and the conversation would stay on disk
    for ever with nobody knowing whose it was. That is what used to happen to all of them."""
    pool = world.channel.pool("tutor")
    say(pool, "u1")
    world.talker.keeps = "disk on fire"
    with pytest.raises(ChannelError) as refused:
        pool.forget("u1")
    assert (refused.value.status, refused.value.retryable) == (502, True)
    assert "u1" in states(pool)
    world.talker.keeps = ""
    assert pool.forget("u1") == (True, [])  # control: asked again, it goes


def test_a_conversation_its_engine_cannot_delete_is_said(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = world.channel.pool("tutor")
    say(pool, "u1")
    [sid] = pool.store.get("u1").transcripts
    monkeypatch.delattr(type(world.talker), "forget")
    assert pool.forget("u1") == (True, [sid]) and pool.rows() == []


@pytest.mark.parametrize("key", ["../etc", "a/b", "-x"])
def test_a_key_that_cannot_be_a_session_is_refused(world: World, key: str) -> None:
    with pytest.raises(ChannelError) as refused:
        world.channel.pool("tutor").begin(key)
    assert refused.value.status == 400


def test_an_unknown_profile_is_404(world: World) -> None:
    with pytest.raises(ChannelError) as refused:
        world.channel.pool("nope")
    assert (refused.value.code, refused.value.status) == ("unknown_profile", 404)


def test_resume_switches_the_key_to_an_earlier_conversation(world: World) -> None:
    """Rule: ``resume`` with an earlier transcript of the key makes it the session again; the
    next message continues it; the one left stays stored (dormant) and can be resumed back;
    ``null`` starts a new conversation on the next message. The state is unchanged."""
    pool = world.channel.pool("tutor")
    first = say(pool, "u1")[0][1]["session_id"]
    assert pool.resume("u1", None) == {
        "session_id": None,
        "previous": first,
        "model": "talker:default",
    }
    second_events = say(pool, "u1", "a new topic")
    second = second_events[0][1]["session_id"]
    assert second != first and second_events[0][1]["resumed"] is False
    assert pool.resume("u1", first) == {
        "session_id": first,
        "previous": second,
        "model": "talker:default",
    }
    assert states(pool) == {"u1": LIVE}
    again = say(pool, "u1", "back to the first")
    assert again[0][1] == {**again[0][1], "session_id": first, "resumed": True}
    assert pool.resume("u1", second) == {
        "session_id": second,
        "previous": first,
        "model": "talker:default",
    }


def test_resume_refuses_what_the_key_never_had(world: World) -> None:
    """Rule: a key reaches its own conversations only (404 unknown_transcript), a key that
    never wrote has none, and a key mid-turn is not switched (409). Control above."""
    pool = world.channel.pool("tutor")
    with pytest.raises(ChannelError) as none:
        pool.resume("u1", "sid-x")
    assert (none.value.code, none.value.status) == ("unknown_transcript", 404)
    say(pool, "u1")
    other = say(pool, "u2")[0][1]["session_id"]
    with pytest.raises(ChannelError) as foreign:
        pool.resume("u1", other)
    assert foreign.value.code == "unknown_transcript"
    pool.busy.add("u1")
    with pytest.raises(ChannelError) as busy:
        pool.resume("u1", None)
    assert busy.value.status == 409


def test_nothing_is_called_archived(world: World) -> None:
    """Rule (terminology): a session that is not live is dormant; "archived" is the
    application's word for its read-only conversations, never a state here."""
    pool = world.channel.pool("tutor")
    say(pool, "u1")
    world.clock.advance(3600)
    assert [r["state"] for r in pool.rows()] == ["dormant"]
    import app_channel.store as store_mod

    assert not hasattr(store_mod, "ARCHIVED") and store_mod.DORMANT == "dormant"


# --- the sessions of an engine that has none ---------------------------------------
@pytest.fixture
def keeping(tmp_path: Path) -> tuple[Any, FakeConversant, FakeConversant]:
    """A profile whose engine keeps no session, and another engine that keeps them."""
    talker, keeper = FakeConversant(), FakeConversant("keeper")
    talker.sessions = False
    text = profile_toml(tmp_path, sessions_in="keeper", answer_field="reply")
    loaded = routes.parse(text, "r.toml", {"talker": talker, "keeper": keeper})
    channel = Channel.build(loaded.profiles, tmp_path / "state", Clock())
    return channel.pool("tutor"), talker, keeper


def test_its_conversation_is_a_session_of_the_engine_the_profile_names(
    keeping: tuple[Any, FakeConversant, FakeConversant], tmp_path: Path
) -> None:
    """Rule: the question is there as soon as the answer starts, and then the answer's own text, not
    the JSON around it. Forgetting the key deletes it."""
    pool, talker, keeper = keeping
    asked: list[int] = []
    talker.gate = lambda: asked.append(len(keeper.noted))
    say(pool, "u1", "hola")
    say(pool, "u1", "otra")
    [sid] = pool.store.get("u1").transcripts
    assert asked == [1, 3]
    assert [(n[0], n[3], n[4]) for n in keeper.noted] == [
        (sid, "user", "hola"),
        (sid, "assistant", "hola"),
        (sid, "user", "otra"),
        (sid, "assistant", "otra"),
    ]
    assert keeper.noted[0][1] == str(tmp_path / "project")
    assert pool.forget("u1") == (True, []) and keeper.deleted == [sid]


def test_its_tokens_are_kept_with_the_answer(
    keeping: tuple[Any, FakeConversant, FakeConversant],
) -> None:
    """Rule: the same count and the same limit the application was told."""
    pool, talker, keeper = keeping
    answer, usage = talker.converse, {"context_tokens": 2348, "context_window": 65536}

    def counted(spec: Any, record: Any, exchange: Any, emit: Any) -> Any:
        found = answer(spec, record, exchange, emit)
        emit("usage", usage)
        return found

    talker.converse = counted
    assert ("usage", usage) in say(pool, "u1", "hola")
    assert keeper.usages == [{}, usage]


def test_what_was_said_before_goes_first_in_a_new_one(
    keeping: tuple[Any, FakeConversant, FakeConversant],
) -> None:
    """Rule: a conversation begun elsewhere is whole from its first line. One that goes on already
    has it."""
    pool, _, keeper = keeping
    before = ({"role": "user", "content": "a"}, {"role": "assistant", "content": "b"})
    for text in ("c", "d"):
        pool.run(pool.begin("u1"), text, None, lambda n, d: None, before)
    assert [n[4] for n in keeper.noted] == ["a", "b", "c", "c", "d", "d"]


def test_keeping_it_never_costs_the_answer(
    keeping: tuple[Any, FakeConversant, FakeConversant],
) -> None:
    pool, _, keeper = keeping
    keeper.keeps = "disk full"
    assert say(pool, "u1", "hola")[-1][0] == "done" and keeper.noted == []


def test_an_engine_with_sessions_of_its_own_is_not_kept_twice(
    keeping: tuple[Any, FakeConversant, FakeConversant],
) -> None:
    pool, talker, keeper = keeping
    talker.sessions = True
    say(pool, "u1", "hola")
    assert keeper.noted == []


@pytest.mark.parametrize(
    ("keys", "said"),
    [
        ({"sessions_in": "nobody"}, "sessions_in"),
        ({"answer_field": "reply"}, "goes with"),
        ({"sessions_in": "talker", "answer_field": "other"}, "answer_field"),
    ],
)
def test_a_profile_that_names_what_is_not_there_is_refused(
    tmp_path: Path, keys: dict[str, str], said: str
) -> None:
    with pytest.raises(ConfigError, match=said):
        routes.parse(profile_toml(tmp_path, **keys), "r.toml", {"talker": FakeConversant()})


def test_a_first_turn_says_its_conversation_before_it_ends(world: World) -> None:
    """Rule: a listing during a key's first answer names the conversation. It failed: the
    session was listed already, and nothing said which key it was of. Control: before the engine
    begins there is none, and afterwards it is the recorded one."""
    pool = world.channel.pool("tutor")
    seen: list[str] = []

    def listed(*_: object) -> str:
        seen.append(str(pool.rows()[0]["session_id"]))
        return seen[-1]

    ticket = pool.begin("u1")
    assert listed() == ""
    pool.run(ticket, "hi", None, listed)
    after = seen[-1]
    assert after and set(seen[1:]) == {after} and len(seen) > 3
    assert listed() == after and pool.begun == {}


def test_a_turn_given_up_reaches_its_engine_and_one_not_begun_never_does(world: World) -> None:
    """Rule (2027-01-01): ``cancel`` sets the running turn's stop, which the engine is given; a
    turn given up before the engine is asked ends ``cancelled`` without asking it; no turn:
    False."""
    pool = world.channel.pool("tutor")
    assert pool.cancel("u1") is False
    inside, release = threading.Event(), threading.Event()
    seen: list[bool] = []

    def hold() -> None:
        inside.set()
        release.wait(5)
        seen.append(world.talker.exchanges[-1][2].stop.is_set())

    world.talker.gate = hold
    thread = threading.Thread(target=say, args=(pool, "u1"))
    thread.start()
    assert inside.wait(5)
    assert pool.cancel("u1") is True
    release.set()
    thread.join(5)
    assert seen == [True]
    world.talker.gate = lambda: None
    asked = len(world.talker.exchanges)
    ticket = pool.begin("u1")
    # By its id only: another turn's id (one that ended) gives this one up never.
    assert ticket.turn and pool.cancel("u1", "an-ended-turn") is False
    assert pool.cancel("u1", ticket.turn) is True
    events: list[tuple[str, Any]] = []
    pool.run(ticket, "hello", None, lambda n, d: events.append((n, d)))
    assert [name for name, _ in events if name != "activity"] == ["start", "error"]
    assert events[-1][1]["code"] == "cancelled"
    assert len(world.talker.exchanges) == asked
    assert pool.cancel("u1") is False


def test_a_messages_effort_goes_to_its_turn_and_stays_the_keys(world: World) -> None:
    """2027-01-01: the effort a message gives reaches the engine, is kept for the key, and the
    next message without one goes on with it; one not of the form is refused."""
    pool = world.channel.pool("tutor")
    ticket = pool.begin("u1", None, "high")
    pool.run(ticket, "hello", None, lambda n, d: None)
    assert world.talker.exchanges[-1][2].effort == "high"
    say(pool, "u1")
    assert world.talker.exchanges[-1][2].effort == "high"
    ticket = pool.begin("u1", None, "low")
    pool.run(ticket, "hello", None, lambda n, d: None)
    assert world.talker.exchanges[-1][2].effort == "low"
    assert pool.store.get("u1").effort == "low"
    say_again = pool.begin("u1", None, "")
    pool.run(say_again, "hello", None, lambda n, d: None)
    assert world.talker.exchanges[-1][2].effort == "" and pool.store.get("u1").effort == ""
    with pytest.raises(ChannelError) as bad:
        pool.begin("u1", None, "Very High!")
    assert bad.value.status == 400
