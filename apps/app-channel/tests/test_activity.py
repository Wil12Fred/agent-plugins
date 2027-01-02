"""What a turn is doing: ``activity`` events, a busy key's ``409`` detail, and following a turn
already running (``GET .../turn``).

Asked for by an application whose users saw nothing while a slow answer was being made, and
who sent the same message again because of it."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from agent_sessions import routes
from agent_sessions.testing import FakeConversant
from conftest import KEY, Clock, events, profile_toml

from app_channel.lifecycle import Channel, ChannelError, Pool
from app_channel.server import ChannelServer

LABELS = (
    'activity_labels = { knowledge_search = "Searching the lessons", thinking = "Pensando", '
    '"*" = "Trabajando" }\n'
)
SEARCH = {"kind": "tool", "tool": "mcp__kb__knowledge_search"}
HIDDEN = {"kind": "tool", "tool": "mcp__private__grade_book"}


def build(tmp_path: Path, labels: str = LABELS) -> tuple[Pool, FakeConversant]:
    talker = FakeConversant()
    loaded = routes.parse(profile_toml(tmp_path) + labels, "r.toml", {"talker": talker})
    channel = Channel.build(loaded.profiles, tmp_path / "state", Clock())
    return channel.pool("tutor"), talker


def say(pool: Pool, key: str = "u1") -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    pool.run(pool.begin(key), "hello", None, lambda n, d: found.append((n, d)))
    return found


def doing(found: list[tuple[str, Any]]) -> list[tuple[str, str]]:
    return [(d["kind"], d["label"]) for n, d in found if n == "activity"]


class Held:
    """A turn of ``u1`` held open inside the engine until :meth:`release`."""

    def __init__(self, pool: Pool, talker: FakeConversant) -> None:
        self.inside, self.free = threading.Event(), threading.Event()
        self.found: list[tuple[str, Any]] = []

        def hold() -> None:
            self.inside.set()
            self.free.wait(5)

        talker.gate = hold
        ticket = pool.begin("u1")
        self.thread = threading.Thread(
            target=pool.run, args=(ticket, "hello", None, lambda n, d: self.found.append((n, d)))
        )
        self.thread.start()
        assert self.inside.wait(5)

    def release(self) -> None:
        self.free.set()
        self.thread.join(5)


def test_activity_says_the_profiles_words_and_never_a_tools_name(tmp_path: Path) -> None:
    """Rule: ``thinking`` comes with ``start`` and ``writing`` with the first ``json.delta``,
    in the profile's words, else fixed English ones; a tool's label is found by its whole name
    or the part after its last ``__``, else the profile's ``*``, else "Working"; two alike in
    a row are one; no event carries a tool's name. Control: without labels the fixed words
    are used."""
    pool, talker = build(tmp_path)
    talker.activities = [SEARCH, SEARCH, HIDDEN, {"kind": "something new"}]
    found = say(pool)
    assert doing(found) == [
        ("thinking", "Pensando"),
        ("tool", "Searching the lessons"),
        ("tool", "Trabajando"),
        ("writing", "Writing"),
    ]
    names = [n for n, _ in found]
    assert names[0] == "start" and names[1] == "activity" and names[-1] == "done"
    assert names.index("json.delta") == names.index("activity", 4) + 1
    said = json.dumps([d for _, d in found])
    assert "mcp__" not in said and "grade_book" not in said
    assert all(d["at"] for n, d in found if n == "activity")
    (tmp_path / "plain").mkdir()
    plain, talker = build(tmp_path / "plain", labels="")
    talker.activities = [SEARCH]
    fixed = [("thinking", "Thinking"), ("tool", "Working"), ("writing", "Writing")]
    assert doing(say(plain)) == fixed


def test_a_busy_key_says_when_its_turn_began_and_what_it_last_did(tmp_path: Path) -> None:
    """Rule: the ``409 busy`` of a key mid-turn carries ``turn {started_at, last_activity}``.
    Control: another refusal has no ``turn``, and once the turn is over the key is admitted."""
    pool, talker = build(tmp_path)
    talker.activities = [SEARCH]
    held = Held(pool, talker)
    with pytest.raises(ChannelError) as refused:
        pool.begin("u1")
    body = refused.value.body()
    assert body["error"]["code"] == "busy" and refused.value.status == 409
    assert body["turn"]["started_at"].endswith("Z")
    assert body["turn"]["last_activity"]["label"] == "Searching the lessons"
    held.release()
    assert "turn" not in ChannelError("capacity", "full", 429, True).body()
    assert pool.begin("u1").key == "u1"


def test_a_watcher_gets_what_was_said_then_the_rest(tmp_path: Path) -> None:
    """Rule: watching a running turn replays its ``start`` and last ``activity`` at once,
    then every later event up to ``done``, the same the caller gets. Control: with no turn
    running, before and after, it is ``404 no_turn``."""
    pool, talker = build(tmp_path)
    with pytest.raises(ChannelError) as none:
        pool.watch("u1", lambda n, d: None)
    assert none.value.status == 404 and none.value.code == "no_turn"
    talker.activities = [SEARCH]
    held = Held(pool, talker)
    seen: list[tuple[str, Any]] = []
    pool.watch("u1", lambda n, d: seen.append((n, d)))
    assert [n for n, _ in seen] == ["start", "activity"]
    assert seen[1][1]["label"] == "Searching the lessons"
    held.release()
    assert [n for n, _ in seen][2:] == ["activity", "json.delta", "done"]
    assert seen[2:] == held.found[-3:]
    with pytest.raises(ChannelError):
        pool.watch("u1", lambda n, d: None)


def test_a_watcher_that_breaks_does_not_stop_the_turn(tmp_path: Path) -> None:
    """Rule: a watcher that fails mid-turn does not stop the turn: the caller still gets
    ``done``. Control: a watcher stopped before the end gets nothing more."""
    pool, talker = build(tmp_path)
    held = Held(pool, talker)

    def broken(name: str, data: Any) -> None:
        if name == "json.delta":
            raise RuntimeError("gone")

    pool.watch("u1", broken)
    quiet: list[str] = []
    stop = pool.watch("u1", lambda n, d: quiet.append(n))
    stop()
    held.release()
    assert held.found[-1][0] == "done"
    assert quiet == ["start", "activity"]


@pytest.fixture
def served(tmp_path: Path) -> Iterator[tuple[Pool, FakeConversant, str]]:
    talker = FakeConversant()
    loaded = routes.parse(profile_toml(tmp_path) + LABELS, "r.toml", {"talker": talker})
    channel = Channel.build(loaded.profiles, tmp_path / "state", Clock())
    server = ChannelServer(("127.0.0.1", 0), channel, KEY, ping_seconds=0.05)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield channel.pool("tutor"), talker, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_following_a_turn_over_http(served: tuple[Pool, FakeConversant, str]) -> None:
    """Rule: ``GET .../sessions/<key>/turn`` streams the running turn from its ``start`` to
    its ``done`` with the turn's ``x-turn``, the message's own, and the busy ``409`` over HTTP
    carries ``turn``. Found by review: without ``x-turn`` a follower could only give up
    whatever turn ran, the next one included. Control: with none running it is ``404
    no_turn`` as JSON, and the message's own stream is unchanged."""
    pool, talker, url = served
    headers = {"Authorization": f"Bearer {KEY}"}
    path = url + "/v1/apps/tutor/sessions/u1"
    idle = httpx.get(path + "/turn", headers=headers, timeout=10)
    assert idle.status_code == 404 and idle.json()["error"]["code"] == "no_turn"
    inside, free = threading.Event(), threading.Event()
    talker.activities = [SEARCH]

    def hold() -> None:
        inside.set()
        free.wait(5)

    talker.gate = hold
    first: dict[str, httpx.Response] = {}

    def send() -> None:
        first["answer"] = httpx.post(
            path + "/messages", json={"text": "hello"}, headers=headers, timeout=10
        )

    sender = threading.Thread(target=send)
    sender.start()
    assert inside.wait(5)
    busy = httpx.post(path + "/messages", json={"text": "again"}, headers=headers, timeout=10)
    assert busy.status_code == 409
    assert busy.json()["turn"]["last_activity"]["label"] == "Searching the lessons"
    followed: dict[str, str] = {}

    def follow() -> None:
        with httpx.stream("GET", path + "/turn", headers=headers, timeout=10) as answer:
            followed["turn"] = answer.headers.get("x-turn", "")
            followed["text"] = "".join(answer.iter_text())

    follower = threading.Thread(target=follow)
    follower.start()
    while not pool.turns["u1"].watchers:
        threading.Event().wait(0.01)
    free.set()
    sender.join(5)
    follower.join(5)
    watched = [n for n, _ in events(followed["text"])]
    assert watched[:2] == ["start", "activity"] and watched[-1] == "done"
    assert followed["turn"] and followed["turn"] == first["answer"].headers["x-turn"]
    own = [n for n, _ in events(first["answer"].text)]
    assert own == ["start", "activity", "activity", "activity", "json.delta", "done"]


def test_a_turn_is_followed_from_the_moment_its_key_is_busy(tmp_path: Path) -> None:
    """Rule: a client told ``409 busy`` can follow the turn at once, even before the engine
    said ``start``; it gets ``start`` when it comes, then the rest. Found by review: between
    ``begin`` and the engine's first line, following answered ``404 no_turn`` for a turn that
    was plainly running, which sends the person to write the message again. Control: once the
    turn is over it is ``404 no_turn``."""
    pool, _talker = build(tmp_path)
    ticket = pool.begin("u1")
    seen: list[tuple[str, Any]] = []
    pool.watch("u1", lambda n, d: seen.append((n, d)))
    assert seen == []
    pool.run(ticket, "hello", None, lambda n, d: None)
    names = [n for n, _ in seen if n != "activity"]
    assert names[0] == "start" and names[-1] == "done"
    with pytest.raises(ChannelError) as over:
        pool.watch("u1", lambda n, d: None)
    assert over.value.code == "no_turn"


def test_a_turn_given_up_before_its_engine_ends_its_followers_too(tmp_path: Path) -> None:
    """Rule: a turn given up before the engine is asked ends ``cancelled`` for whoever follows
    it, not only for the caller. Found by review: the error went to the caller alone, so a
    follower's stream waited for good. Control: the caller gets the same end."""
    pool, talker = build(tmp_path)
    ticket = pool.begin("u1")
    followed: list[tuple[str, Any]] = []
    pool.watch("u1", lambda n, d: followed.append((n, d)))
    assert pool.cancel("u1", ticket.turn) is True
    caller: list[tuple[str, Any]] = []
    pool.run(ticket, "hello", None, lambda n, d: caller.append((n, d)))
    assert caller[-1][0] == "error" and caller[-1][1]["code"] == "cancelled"
    assert followed[-1] == caller[-1]
    assert talker.exchanges == []


def test_a_turn_that_ends_without_its_last_event_closes_its_followers(tmp_path: Path) -> None:
    """Rule: when a turn's slot is given back while someone still follows it (no ``done`` or
    ``error`` reached them), they get an ``error``, never a stream that waits for good.
    Control: the key is free again afterwards."""
    pool, _talker = build(tmp_path)
    ticket = pool.begin("u1")
    followed: list[tuple[str, Any]] = []
    pool.watch("u1", lambda n, d: followed.append((n, d)))
    pool._end(ticket, None)  # noqa: SLF001 - the path no engine takes on purpose
    assert [n for n, _ in followed] == ["error"]
    assert followed[0][1]["code"] == "upstream" and followed[0][1]["retryable"] is True
    assert pool.begin("u1").key == "u1"
