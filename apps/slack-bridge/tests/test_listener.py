"""A Slack event in, through the real session manager's policy, and what reaches the engine
and Slack."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from agent_sessions.ports import Outcome
from agent_sessions.testing import FakeEngine
from conftest import (
    ALERTS,
    BOT_USER,
    CONTROL,
    HUMAN,
    OURS,
    PARENT_TS,
    QA,
    SID,
    STRANGER,
    TS,
    TS2,
    Bridge,
    FakeSlack,
    event,
    reply,
    route,
)

ALERT = "🚨 Ticket crítico\n*Ticket:* ABC-123\n*Motivo:* no carga"
TOOL = {"bot_id": "B0U", "app_id": "A0U"}
EMAIL = {
    "mode": "email",
    "title": "Your app was rejected",
    "plain_text": "Guideline 2.1",
}


@pytest.fixture
def thread(bridge: Bridge) -> Bridge:
    bridge.slack.threads = {PARENT_TS: [OURS]}
    return bridge


# --- the app's own chat with a person -----------------------------------------
def test_a_direct_message_is_an_instruction_of_a_named_person(bridge: Bridge) -> None:
    """Rule: the Messages tab drives sessions as the control channel does. It used to drop what
    was written there without a word. Controls: a stranger, and another channel, do nothing."""
    chat = {"channel": f"D{HUMAN}", "channel_type": "im"}
    bridge.deliver(event("haz", **{**chat, "user": STRANGER}))
    bridge.deliver(event("haz", channel="C0OTHER", channel_type="channel"))
    assert bridge.opened == [] and bridge.slack.calls == []
    bridge.deliver(event("haz", **chat))
    assert bridge.opened == [("agent", "haz")]
    assert {p["channel"] for p in bridge.slack.posts} == {f"D{HUMAN}"}
    first = event("haz")
    bridge.slack.threads = {PARENT_TS: [first, {**OURS, "ts": TS}]}
    bridge.deliver(reply("sigue", ts=TS2, parent_user_id=HUMAN, **chat))
    assert bridge.sent == [(SID, "sigue")]


def test_without_a_list_of_people_a_direct_message_is_nobodys(
    tmp_path: Path, slack: FakeSlack
) -> None:
    """Rule: an open list means the control channel's members; a direct message may come from
    the whole workspace. Control: the same message in the control channel is taken."""
    bridge = Bridge(
        tmp_path, slack, env={"SLACK_ALLOWED_USER_IDS": None, "SLACK_PRIVATE_USER_ID": None}
    )
    bridge.deliver(event("haz", channel=f"D{HUMAN}", channel_type="im"))
    assert bridge.opened == []
    bridge.deliver(event("haz"))
    assert bridge.opened == [("agent", "haz")]


# --- top level ----------------------------------------------------------------
def test_a_new_session_posts_its_answer_and_removes_the_pending_note(bridge: Bridge) -> None:
    """Rule: the notification shows the answer; the blocks say where the session is."""
    bridge.deliver(event("arregla el panel"))
    assert bridge.opened == [("agent", "arregla el panel")]
    pending, answer = bridge.slack.posts
    assert pending["text"] == "🆕 agent · ⏳ procesando…" and pending["thread_ts"] == TS
    assert answer["text"] == "hecho"
    assert f"<@{HUMAN}> hecho" in answer["blocks"][0]["text"]["text"]
    assert bridge.slack.of("chat.update")[0]["text"] == f"🆕 `{SID[:8]}` en aquí · ⏳"
    assert bridge.slack.of("chat.delete")


@pytest.mark.parametrize(
    ("text", "engine", "prompt"),
    [
        ("codex revisa el build", "codex", "revisa el build"),
        ("Codex: revisa", "codex", "revisa"),
        ("codex", "agent", "codex"),
        ("usa codex para esto", "agent", "usa codex para esto"),
        ("codexa algo", "agent", "codexa algo"),
    ],
)
def test_only_a_codex_prefixed_message_routes_to_codex(
    tmp_path: Path, slack: FakeSlack, text: str, engine: str, prompt: str
) -> None:
    engines = [FakeEngine("agent", sid=SID), FakeEngine("codex", sid="x", wake_word="codex")]
    bridge = Bridge(tmp_path, slack, engines=engines)
    bridge.deliver(event(text))
    assert bridge.opened == [(engine, prompt)]


def test_a_top_level_user_token_post_never_opens_a_session(bridge: Bridge) -> None:
    bridge.deliver(event(f"{SID[:8]} responde", **TOOL))
    assert bridge.opened == [] and bridge.sent == []


def test_the_other_channels_are_ignored(bridge: Bridge) -> None:
    """Rule: the app receives every message in the workspace."""
    bridge.deliver(event("hola", channel="C0OTHER"))
    assert bridge.opened == []


# --- replies ------------------------------------------------------------------
def test_user_token_reply_in_a_bridge_thread_is_dispatched(thread: Bridge) -> None:
    thread.deliver(reply(f"{SID[:8]} responde OK", **TOOL))
    assert thread.sent == [(SID, "responde OK")]
    note, answer = thread.slack.posts
    assert note["text"] == f"{SID[:8]}\n\nEnviado; procesando..."
    assert answer["text"].startswith(f"{SID[:8]} <@{HUMAN}> agent: responde OK")


@pytest.mark.parametrize(
    "change",
    [
        {"parent_user_id": HUMAN},  # a thread a human started, not the bridge
        {"user": BOT_USER},  # the bridge's own answer
        {"text": "Listo, ya puse el modal."},  # an agent's reply
        {"user": STRANGER},
    ],
)
def test_every_other_app_stamped_post_stays_dropped(thread: Bridge, change: dict[str, Any]) -> None:
    thread.deliver({**reply(f"{SID[:8]} responde", **TOOL), **change})
    assert thread.sent == []


def test_reading_a_human_thread_ignores_the_user_token_post(thread: Bridge) -> None:
    """The event does not say who started the thread; Slack does."""
    thread.slack.threads = {PARENT_TS: [{**OURS, "user": HUMAN, "bot_id": None}]}
    thread.deliver(reply(f"{SID[:8]} x", parent_user_id=None, **TOOL))
    assert thread.sent == []


def test_reading_a_bridge_thread_keeps_the_user_token_instruction(thread: Bridge) -> None:
    thread.deliver(reply(f"{SID[:8]} x", parent_user_id=None, **TOOL))
    assert thread.sent == [(SID, "x")]


@pytest.mark.parametrize("subtype", ["file_share", "thread_broadcast"])
def test_a_reply_with_a_screenshot_is_still_dispatched(thread: Bridge, subtype: str) -> None:
    thread.deliver(reply("mira esto", subtype=subtype))
    assert thread.sent == [(SID, "mira esto")]


def test_a_screenshot_reaches_the_session_by_path_or_by_reason(thread: Bridge) -> None:
    shot = {"id": "F1", "name": "a.png", "url_private": "https://evil.example/x"}
    thread.deliver(reply("mira", subtype="file_share", files=[shot]))
    [(_, prompt)] = thread.sent
    assert prompt.startswith("mira\n\nAdjuntos de Slack") and "enlace externo" in prompt


def test_reading_a_thread_collects_only_the_humans_files(thread: Bridge) -> None:
    """Rule: only what arrived with the instruction; not the bridge's files, nor older ones."""
    old = {"ts": "1.1", "user": HUMAN, "text": "viejo", "files": [{"id": "OLD", "name": "old"}]}
    bots = {"ts": "1.2", "user": BOT_USER, "text": "x", "files": [{"id": "F9", "name": "bot"}]}
    thread.slack.threads = {PARENT_TS: [OURS, old, bots]}
    thread.deliver(reply("modal", files=[{"id": "F1", "name": "new"}]))
    [(_, prompt)] = thread.sent
    assert "- new" in prompt and "old" not in prompt and "bot" not in prompt


def test_the_listener_passes_the_triggering_ts(thread: Bridge) -> None:
    """Rule: only the reply that arrived is sent; every human message of the thread used to go
    out each time, glued to old ones."""
    old = {"ts": "1.1", "user": HUMAN, "text": "pedido viejo"}
    thread.slack.threads = {PARENT_TS: [OURS, old]}
    thread.deliver(reply("pon un modal"))
    assert thread.sent == [(SID, "pon un modal")]


# --- what a thread resolves to ------------------------------------------------
@pytest.mark.parametrize(
    ("parent", "text", "sent"),
    [
        (f"`{SID[:8]}` hola", "sigue con esto", [(SID, "sigue con esto")]),
        (f"*`{SID[:8]}`*", "sigue", [(SID, "sigue")]),
        ("hola", SID[:8], [(SID, "")]),
        ("hola", f"{SID[:8]} revisa esto", [(SID, "revisa esto")]),
        ("hola", f"revisa {SID[:8]} esto", [(SID, "revisa  esto")]),
        ("hola", "zzzzzzzz revisa esto", []),
        ("hola", "Si te fijas, de cafe", []),
        (f"`{SID[:8]}`", SID[:8], [(SID, "")]),
        (f"`{SID[:8]}`", f"{SID[:8]} haz esto", [(SID, "haz esto")]),
    ],
    ids=[
        "parent_names_the_session", "markdown_wrapped_id_in_the_parent", "bare_session_id",
        "leading_session_id", "id_inside_the_reply", "unknown_first_token", "ordinary_prose",
        "the_threads_own_id_alone", "an_id_typed_first_is_an_address",
    ],
)  # fmt: skip
def test_what_a_thread_resolves_to(
    thread: Bridge, parent: str, text: str, sent: list[tuple[str, str]]
) -> None:
    """Rule: the bridge's own post names the session; an id typed first is an address."""
    thread.slack.threads = {PARENT_TS: [{**OURS, "text": parent}]}
    thread.deliver(reply(text))
    assert thread.sent == sent


def test_another_sessions_id_typed_first_wins_over_the_threads(
    tmp_path: Path, slack: FakeSlack
) -> None:
    other = "0c10ced0-0000-4000-8000-000000000002"
    bridge = Bridge(tmp_path, slack, engines=[FakeEngine("agent", sids=(SID, other))])
    slack.threads = {PARENT_TS: [OURS]}
    bridge.deliver(reply(f"{other[:8]} haz esto"))
    assert bridge.sent == [(other, "haz esto")]


def test_no_replies_resolves_to_nothing(thread: Bridge) -> None:
    thread.deliver(reply(""))
    assert thread.sent == [] and thread.slack.posts == []


# --- alert routes -------------------------------------------------------------
def alert(text: str = ALERT, **more: Any) -> dict[str, Any]:
    return event(text, **{"channel": ALERTS, "user": "U0REPORTER", **more})


def answer(text: str, **more: Any) -> dict[str, Any]:
    base = {"thread_ts": TS, "ts": TS2, "parent_user_id": "U0REPORTER"}
    return alert(text, **{**base, **more})


def test_listener_routes_an_alert_and_its_replies(routed: Bridge) -> None:
    routed.deliver(alert())
    routed.deliver(answer("ya carga"))
    first, second = routed.prompts
    assert "Ticket: ABC-123. Ticket: ABC-123; Motivo: no carga." in first
    assert "slack-bridge items set C0ALERTS:" in first
    assert "Respuesta en el hilo de la alerta ABC-123" in second and "«ya carga»" in second
    assert routed.slack.posts == []  # nothing is ever written to a watched channel


@pytest.mark.parametrize(
    "raw",
    [
        alert("hola equipo"),
        alert(subtype="message_changed"),
        alert(user=BOT_USER, bot_id="B0BRIDGE"),
        alert(user=None),
        answer("sin alerta previa"),
    ],
)
def test_listener_ignores_chatter_edits_and_bots(routed: Bridge, raw: dict[str, Any]) -> None:
    routed.deliver(raw)
    assert routed.prompts == []


@pytest.mark.parametrize("subtype", ["file_share", "thread_broadcast"])
def test_listener_routes_a_person_post_that_carries_a_subtype(routed: Bridge, subtype: str) -> None:
    """Rule: a question with screenshots arrives as ``file_share``; it was lost."""
    routed.deliver(alert("¿cómo se hace?", channel=QA, subtype=subtype))
    assert len(routed.prompts) == 1


def test_listener_drops_a_redelivered_alert(routed: Bridge) -> None:
    routed.deliver(alert())
    routed.deliver(alert())
    routed.restart().deliver(alert())
    assert len(routed.prompts) == 1


def test_a_human_post_carrying_an_app_bot_id_is_accepted_as_an_alert(routed: Bridge) -> None:
    """Rule: a person posting with a user token is still that person, in a watched channel."""
    routed.deliver(alert(**TOOL))
    assert len(routed.prompts) == 1


def test_an_app_posted_thread_reply_is_never_routed_back_in_any_route(routed: Bridge) -> None:
    """Rule: the worker replies as its operator; routed back, it would answer itself."""
    routed.deliver(alert())
    routed.deliver(answer("listo", **TOOL))
    assert len(routed.prompts) == 1


def test_the_bridge_own_bot_user_is_never_an_alert(routed: Bridge) -> None:
    routed.deliver(alert("¿pregunta?", channel=QA, user=BOT_USER))
    assert routed.prompts == []


@pytest.mark.parametrize(
    ("files", "text", "routed_"),
    [
        ([EMAIL], "", True),
        ([{"filetype": "email", "title": "Your app was rejected"}], "", True),
        ([{**EMAIL, "title": "Ready for sale", "plain_text": ""}], "", False),
        ([{"mode": "email", "name": "x", "preview_plain_text": "rejected"}], "", True),
        ([EMAIL], "otra cosa", False),
        ([{"name": "rejected.png", "title": "rejected"}], "", False),
    ],
    ids=["subject", "filetype", "no_phrase", "preview", "text_wins", "a_screenshot_is_no_text"],
)  # fmt: skip
def test_a_forwarded_email_is_matched_by_its_subject(
    routed: Bridge, files: list[dict[str, Any]], text: str, routed_: bool
) -> None:
    """Rule: Slack's email integration posts an empty text and the email as a file."""
    routed.routes = route(routed.tmp, trigger="rejected", channel_triggers=None, channels=[ALERTS])
    routed.restart().deliver(alert(text, user="USLACKBOT", subtype="file_share", files=files))
    assert bool(routed.prompts) is routed_


def test_a_forwarded_email_never_opens_a_session(bridge: Bridge) -> None:
    """Control: the same event in the control channel, with everybody allowed."""
    bridge.env = {"SLACK_ALLOWED_USER_IDS": None, "SLACK_PRIVATE_USER_ID": None}
    bridge.restart().deliver(event("", user="USLACKBOT", subtype="file_share", files=[EMAIL]))
    assert bridge.opened == []


def test_a_channel_a_route_owns_never_opens_a_session(routed: Bridge) -> None:
    routed.routes = route(routed.tmp, channels=[CONTROL], channel_triggers=None)
    routed.restart().deliver(event("hola"))
    assert routed.opened == [] and routed.prompts == []
    routed.slack.threads = {PARENT_TS: [OURS]}
    routed.deliver(reply("sigue", parent_user_id=None, ts=TS2))  # control: our own thread there
    assert routed.sent == [(SID, "sigue")]


def test_the_control_channel_keeps_dropping_bot_id_posts(routed: Bridge) -> None:
    routed.deliver(event("hola", **TOOL))
    assert routed.opened == []
    routed.deliver(event("hola", ts=TS2))  # control
    assert routed.opened == [("agent", "hola")]


def test_catch_up_reads_slack_as_the_listener_does(routed: Bridge) -> None:
    """Rule: what arrived while nobody listened, oldest first, unless somebody answered."""
    routed.slack.pages = [
        [
            {"ts": "1796100000.2", "user": "U0R", "text": ALERT, "reply_count": 1},
            {"ts": "1796100000.3", "user": "U0R", "text": "TICKET CRITICO ABC-3"},
            {"ts": "1796100000.1", "user": "U0R", "text": "TICKET CRITICO ABC-1"},
            {"ts": "1796100000.4", "user": BOT_USER, "text": ALERT},
            {"ts": "1796100000.5", "user": "U0R", "text": ALERT, "thread_ts": "1796000000.1"},
        ]
    ]
    routed.routes = route(routed.tmp, channels=[ALERTS], channel_triggers=None)
    routed.restart().core.catch_up().run(routed.channel)
    assert [("ABC-1" in p, "ABC-3" in p) for p in routed.prompts] == [(True, False), (False, True)]


def test_a_worker_that_cannot_be_used_is_announced_in_the_control_channel(routed: Bridge) -> None:
    routed.env = {"SLACK_WORKSPACE_URL": "https://team.slack.com"}
    routed.restart().worker.outcome = Outcome("error", "not ours")
    routed.deliver(alert())
    [post] = routed.slack.posts
    assert post["channel"] == CONTROL and "Motivo: not ours" in post["text"]
    assert (
        f"<https://team.slack.com/archives/{ALERTS}/p{TS.replace('.', '')}|{ALERTS}:{TS}>"
        in post["text"]
    )  # noqa: E501
    assert post["text"].endswith("`slack-bridge worker restart`.")
