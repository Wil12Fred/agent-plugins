"""What every message a channel receives becomes: the guards, in order, and the two paths."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    ALERT_TEXT,
    ALERTS,
    CONTROL,
    HUMAN,
    QA,
    REPORTER,
    SELF_USER,
    TS,
    TS2,
    World,
    reply,
    route_toml,
    top,
)

from agent_sessions.conversation import Conversation, Dedup
from agent_sessions.ports import PERSON, SELF, SYSTEM, TOOL, Attachment, Message
from agent_sessions.testing import FakeEngine

SID = "0a1b2c3d-x"


def ours(hint: str = SID, **k: Any) -> Message:
    """What reading a thread that we started finds."""
    return top("7 sesiones", user=SELF_USER, kind=SELF, thread_owned=True, thread_hint=hint, **k)


def said(text: str, **k: Any) -> Message:
    return reply(text, channel=CONTROL, **{"user": HUMAN, **k})


@pytest.fixture
def thread(world: World) -> World:
    world.chat.contexts[TS] = ours()
    return world


# --- top level ----------------------------------------------------------------
def test_a_top_level_message_opens_a_session_in_its_thread(world: World) -> None:
    world.deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert world.opened == ["hola"] and world.prompts == []
    pending, final = world.chat.posts
    assert pending["text"] == "🆕 agent · ⏳ procesando…" and pending["thread"] == TS
    assert world.chat.edits == ["🆕 `0a1b2c3d` en aquí · ⏳"]
    assert final == {
        "channel": CONTROL,
        "thread": TS,
        "session": SID,
        "text": f"🆕 *Sesión nueva* `0a1b2c3d` en aquí\n<@{HUMAN}> hecho",
    }
    assert world.chat.deleted == ["p1"]


def test_the_first_word_chooses_the_engine(world: World) -> None:
    other = FakeEngine("codi", wake_word="codi")
    world.engines.append(other)
    world.restart().deliver(top("Codi revisa", channel=CONTROL, user=HUMAN))
    assert other.sent[0][1] == "revisa" and world.engines[0].sent == []


def test_a_live_session_answer_is_polled_until_it_stops_growing(world: World) -> None:
    world.engines[0].answer = None
    growing = iter(["", "a", "ab", "ab", "ab", "never read"])
    world.engines[0].last_response = lambda sid: next(growing)  # type: ignore[method-assign]
    world.deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert world.chat.posts[-1]["text"].endswith(f"<@{HUMAN}> ab")


def test_the_wait_for_a_first_answer_ends(world: World) -> None:
    world.engines[0].answer, world.engines[0].last = None, ""
    world.deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert "aún sin respuesta" in world.chat.posts[-1]["text"]
    assert 240 <= world.clock.mono < 250


def test_a_session_that_does_not_open_says_where_it_failed(tmp_path: Path) -> None:
    world = World(tmp_path, engines=[FakeEngine("agent", answer=None)])
    world.deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert world.chat.posts[-1] == {"channel": CONTROL, "thread": TS, "session": "", "text": "aquí"}
    assert world.chat.edits == []


def test_a_channel_that_is_down_does_not_lose_the_pending_note(world: World) -> None:
    """Rule: the note is removed only once the answer is there."""
    posts = world.chat.post

    def final_fails(*a: Any, **k: Any) -> str:
        if k.get("session"):
            raise OSError("down")
        return posts(*a, **k)

    world.chat.post = final_fails  # type: ignore[method-assign]
    world.deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert world.opened == ["hola"] and world.chat.deleted == []


# --- guards ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "message",
    [
        top("x", channel="C0ELSEWHERE", user=HUMAN),
        top("x", channel=CONTROL, user=HUMAN, kind=SYSTEM),
        top("x", channel=CONTROL, user=HUMAN, kind=TOOL),
        top(f"{SID} x", channel=CONTROL, user=HUMAN, kind=TOOL),  # top level, even addressed
        top("x", channel=CONTROL, user=SELF_USER, kind=SELF),
        top("x", channel=CONTROL, user="U0STRANGER"),
        top("x", channel=CONTROL, user=""),
        top("x", channel=CONTROL, user=HUMAN, ts=""),
        top("   ", channel=CONTROL, user=HUMAN),
    ],
)
def test_what_opens_no_session(world: World, message: Message) -> None:
    world.deliver(message)
    assert world.opened == [] and world.sent == [] and world.chat.posts == []
    world.deliver(top("x", channel=CONTROL, user=HUMAN, ts=TS2))
    assert world.opened == ["x"]  # control


def test_an_open_allowlist_never_lets_our_own_posts_in(tmp_path: Path) -> None:
    """Rule: the reply loop. With no list configured anybody may write, and the completion
    notice still opens nothing."""
    world = World(tmp_path, engines=[FakeEngine(sid=SID)], options={"allowed_users": []})
    for kind in (SELF, TOOL, SYSTEM):
        world.deliver(top("listo", channel=CONTROL, user=SELF_USER, kind=kind))
    assert world.opened == []
    world.deliver(top("hola", channel=CONTROL, user="U0ANYONE", ts=TS2))
    assert world.opened == ["hola"]


def test_a_redelivery_is_handled_once(world: World) -> None:
    for _ in range(2):
        world.deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert world.opened == ["hola"]


def test_an_ignored_message_does_not_consume_its_id(world: World) -> None:
    """Rule: the dedup is the last guard; an edit must not swallow the message it edits."""
    world.deliver(top("hola", channel=CONTROL, user=HUMAN, kind=SYSTEM))
    world.deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert world.opened == ["hola"]


def test_the_dedup_forgets_the_oldest() -> None:
    dedup = Dedup(2)
    assert [dedup.seen(x) for x in ("a", "b", "a", "c", "a")] == [False, False, True, False, False]


def test_without_an_engine_a_message_is_logged_and_nothing_breaks(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    World(tmp_path).deliver(top("hola", channel=CONTROL, user=HUMAN))
    assert "no agent engine is installed" in caplog.text


# --- replies ----------------------------------------------------------------------
def test_a_reply_goes_to_the_threads_session_and_is_answered_there(thread: World) -> None:
    thread.deliver(said("pon un modal"))
    assert thread.sent == [(SID, "pon un modal")]
    sent, answer = thread.chat.posts
    assert sent["text"] == f"{SID}\n\nEnviado; procesando..."
    assert answer == {
        "channel": CONTROL,
        "thread": TS,
        "session": SID,
        "text": f"0a1b2c3d <@{HUMAN}> agent: pon un modal",
    }
    assert thread.chat.marked == [(CONTROL, TS)]


def test_the_answer_mentions_who_asked(thread: World) -> None:
    """Rule: with several people allowed, one's answer must not notify another."""
    thread.options["allowed_users"] = [HUMAN, "U2"]
    thread.restart()
    thread.deliver(said("pon un modal", user="U2"))
    assert thread.chat.posts[-1]["text"] == "0a1b2c3d <@U2> agent: pon un modal"


def test_with_mentions_off_nobody_is_mentioned(thread: World) -> None:
    thread.options["mention_user"] = ""
    thread.restart()
    thread.deliver(said("pon un modal"))
    assert thread.chat.posts[-1]["text"] == "0a1b2c3d agent: pon un modal"


def test_only_the_triggering_reply_is_sent(thread: World) -> None:
    """Rule: every human message of the thread went out each time, so a new request arrived
    glued to old ones."""
    thread.deliver(said("pedido viejo"))
    thread.deliver(said("pon un modal", ts="1795564700.1"))
    assert [t for _, t in thread.sent] == ["pedido viejo", "pon un modal"]


def test_a_bare_id_shows_the_last_response_and_announces_nothing(thread: World) -> None:
    thread.deliver(said("0a1b2c3d", attachments=(Attachment("a.png"),)))
    assert thread.sent == [(SID, "")] and len(thread.chat.posts) == 1
    assert thread.chat.fetched == 0


def test_a_thread_that_names_no_session_is_left_alone(world: World) -> None:
    world.deliver(said("Si te fijas, revisa"))
    assert world.sent == [] and world.chat.posts == []


def test_an_unreadable_thread_dispatches_nothing(
    thread: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(message: Message) -> Message:
        raise OSError("rate limited")

    monkeypatch.setattr(thread.chat, "context", broken)
    thread.deliver(said("pon un modal"))
    assert thread.sent == [] and thread.chat.posts == []


def test_an_answer_that_cannot_be_posted_does_not_raise(thread: World) -> None:
    posts = thread.chat.post

    def second_fails(*a: Any, **k: Any) -> str:
        if k.get("session"):
            raise OSError("down")
        return posts(*a, **k)

    thread.chat.post = second_fails  # type: ignore[method-assign]
    thread.deliver(said("pon un modal"))
    assert len(thread.sent) == 1


def test_attachments_are_fetched_and_named(thread: World) -> None:
    thread.chat.files["shot.jpg"] = Attachment("shot.jpg", Path("/cache/shot.jpg"))
    files = (Attachment("shot.jpg"), Attachment("b.png", problem="es un enlace externo"))
    thread.deliver(said("modal", attachments=files, plain=False))
    [(_, text)] = thread.sent
    assert "- /cache/shot.jpg" in text and "b.png (no descargado: es un enlace" in text


def test_a_reply_that_is_only_a_file_reaches_the_session(thread: World) -> None:
    thread.deliver(said("", attachments=(Attachment("a.png", Path("/c/a.png")),), plain=False))
    assert thread.sent[0][1].startswith("Revisa los adjuntos.")


def test_a_failed_fetch_is_told_to_the_session(
    thread: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(message: Message) -> Message:
        raise OSError("sin permiso")

    monkeypatch.setattr(thread.chat, "fetch", broken)
    thread.deliver(said("modal", attachments=(Attachment("a.png"),)))
    assert "a.png (no descargado: sin permiso)" in thread.sent[0][1]


# --- posts made through the API -----------------------------------------------------
def tool(text: str = "0a1b2c3d responde OK", **k: Any) -> Message:
    return said(text, kind=TOOL, **{"thread_owned": True, **k})


def test_a_listed_persons_tool_post_in_our_thread_is_dispatched(thread: World) -> None:
    thread.deliver(tool())
    assert thread.sent == [(SID, "responde OK")]


@pytest.mark.parametrize(
    "change",
    [
        {"thread_owned": False},  # a thread a human started
        {"user": SELF_USER, "kind": SELF},  # our own answer
        {"text": "Listo, ya puse el modal."},  # an agent's reply
        {"user": "U0STRANGER"},
        {"plain": False},
    ],
)
def test_every_other_tool_post_stays_dropped(thread: World, change: dict[str, Any]) -> None:
    thread.deliver(replace(tool(), **{{"user": "author"}.get(k, k): v for k, v in change.items()}))
    assert thread.sent == []


def test_who_started_a_thread_is_asked_only_when_it_matters(thread: World) -> None:
    """Rule: finding out calls the service; a busy channel's chatter must not."""
    thread.deliver(tool("una respuesta cualquiera", thread_owned=None))
    assert thread.chat.reads == 0
    thread.deliver(tool(thread_owned=None))
    assert thread.sent == [(SID, "responde OK")] and thread.chat.reads >= 1


# --- a channel a route claims -----------------------------------------------------
def test_a_route_gets_its_items_and_their_replies(world: World) -> None:
    world.deliver(top(ALERT_TEXT))
    world.deliver(reply("sigue fallando"))
    assert len(world.prompts) == 2 and world.chat.posts == [] and world.opened == []


@pytest.mark.parametrize(
    "message",
    [
        top("buenos días equipo"),
        top("alguien revisa el deploy?", user=HUMAN),
        reply("en otro hilo", thread="1795560000.1"),
        top(ALERT_TEXT, kind=SYSTEM),
    ],
)
def test_chatter_in_a_watched_channel_is_nothing(world: World, message: Message) -> None:
    world.deliver(message)
    assert world.prompts == [] and world.opened == [] and world.sent == []


@pytest.fixture
def claimed(tmp_path: Path, project: Path) -> World:
    toml = route_toml(project, channels=[ALERTS, CONTROL], channel_triggers={})
    return World(tmp_path, toml, [FakeEngine("agent", sid=SID)])


def test_a_control_channel_a_route_claims_never_opens_a_session(claimed: World) -> None:
    """Rule: once a route claims it, the route owns it; what is not an item is chatter."""
    claimed.deliver(top("hola", channel=CONTROL, user=HUMAN))
    claimed.deliver(top("x", channel=CONTROL, user=HUMAN, kind=TOOL, ts=TS2))
    assert claimed.opened == [] and claimed.prompts == []
    claimed.deliver(top(ALERT_TEXT, channel=CONTROL, user=HUMAN, ts="1795564601.0"))
    assert claimed.opened == [] and len(claimed.prompts) == 1  # control


def test_a_reply_in_our_own_thread_is_the_sessions_even_there(claimed: World) -> None:
    """Rule: a reply to a session card was swallowed by the alert path. Control: a reply in
    somebody else's thread is the route's, and nobody's when it follows no item."""
    claimed.chat.contexts[TS] = ours()
    claimed.deliver(said("sigue", thread_owned=None))
    assert claimed.sent == [(SID, "sigue")]
    claimed.deliver(said("sigue", thread="1795560000.1", ts="1795564700.2", thread_owned=None))
    assert len(claimed.sent) == 1 and claimed.prompts == []


def test_a_thread_whose_owner_cannot_be_read_is_the_routes(
    claimed: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    claimed.chat.contexts[TS] = ours()
    read, calls = claimed.chat.context, iter([OSError("down")])

    def first_fails(message: Message) -> Message:
        for problem in calls:
            raise problem
        return read(message)

    monkeypatch.setattr(claimed.chat, "context", first_fails)
    claimed.deliver(said("sigue", thread_owned=None))
    assert claimed.sent == []


def test_an_alert_never_reaches_the_control_path_even_without_dedup(
    claimed: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the return is explicit; it must not rest on the dedup blocking the fall-through."""
    monkeypatch.setattr(claimed.core.dedup, "seen", lambda key: False)
    claimed.deliver(top(ALERT_TEXT, channel=CONTROL, user=HUMAN))
    assert len(claimed.prompts) == 1 and claimed.opened == []


def test_a_message_that_is_not_an_alert_keeps_its_own_dedup(world: World) -> None:
    """Rule: only an event consumes its id on this path."""
    message = top("hola", channel=QA, user=HUMAN)
    route = world.core.routes.find(QA, "chat")
    assert route is not None
    talk = Conversation(world.chat, world.core)
    assert talk.receive_alert(message, route) is None
    event = talk.receive_alert(replace(message, author=REPORTER, kind=PERSON), route)
    assert event is not None and len(world.prompts) == 1
