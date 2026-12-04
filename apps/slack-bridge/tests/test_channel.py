"""The plugin against the session manager's channel port, over a fake Slack."""

from __future__ import annotations

from importlib.metadata import entry_points

import pytest
from agent_sessions.registry import Registry
from agent_sessions.testing import check_channel
from conftest import (
    ALERTS,
    BOT_USER,
    CONTROL,
    HUMAN,
    OURS,
    PARENT_TS,
    SID,
    STRANGER,
    TS,
    Bridge,
    FakeSlack,
    make_config,
    reply,
    route,
)

from slackbridge import config as config_mod
from slackbridge.channel import CHANNEL, SlackChannel

CARD = {
    "type": "actions",
    "elements": [{"type": "button", "action_id": "sess_continue", "value": SID}],
}


def test_the_plugin_is_found_by_entry_point_and_keeps_the_contract() -> None:
    [point] = [p for p in entry_points(group="agent_sessions.channels") if p.name == "slack"]
    assert point.load() is CHANNEL and CHANNEL.label == "Slack"
    assert CHANNEL in Registry().channels()
    check_channel(SlackChannel(make_config(SLACK_WORKSPACE_URL="https://team.slack.com")))
    check_channel(SlackChannel(make_config()))


# --- writing ---------------------------------------------------------------------------------
def test_an_answer_goes_out_with_its_buttons_and_a_short_notification(bridge: Bridge) -> None:
    """Rule: Slack shows ``text`` only in the notification of a message with blocks."""
    ts = bridge.channel.post(CONTROL, "x" * 500, thread=PARENT_TS, session=SID)
    [post] = bridge.slack.posts
    assert ts and post["thread_ts"] == PARENT_TS and post["text"] == "x" * 150
    assert "x" * 500 in post["blocks"][0]["text"]["text"]


def test_a_preview_replaces_the_notification_only(bridge: Bridge) -> None:
    bridge.channel.post(CONTROL, "🆕 dónde está\nhola", session=SID, preview="hola")
    bridge.channel.post(CONTROL, "y" * 500)
    first, second = bridge.slack.posts
    assert first["text"] == "hola" and "dónde está" in first["blocks"][0]["text"]["text"]
    assert second["text"] == "y" * 500 and "blocks" not in second  # control: nothing is cut


def test_everything_is_posted_as_the_bot(bridge: Bridge) -> None:
    """Rule: posted as the user, our own answers would be read back as instructions."""
    bridge.channel.post(CONTROL, "a")
    bridge.channel.edit(CONTROL, TS, "b")
    bridge.channel.delete(CONTROL, TS)
    assert {identity for _, identity, _ in bridge.slack.calls} == {"xoxb"}


def test_a_parent_of_ours_is_marked_once(bridge: Bridge) -> None:
    section = {"type": "section", "text": {"type": "mrkdwn", "text": "hola"}}
    for parent, marked in (
        ({**OURS, "blocks": [section]}, "🛠 Trabajando · hola"),
        ({**OURS, "blocks": [{**section, "text": {"text": "🛠 Trabajando · x"}}]}, None),
        ({**OURS, "user": HUMAN, "blocks": [section]}, None),
        (OURS, None),
    ):
        bridge.slack.calls.clear()
        bridge.slack.threads = {PARENT_TS: [{**parent}]}
        bridge.channel.mark_working(CONTROL, PARENT_TS)
        updates = bridge.slack.of("chat.update")
        assert [u["blocks"][0]["text"]["text"] for u in updates] == ([marked] if marked else [])


URL = f"https://x.slack.com/archives/{ALERTS}/p1796199999000001"


# --- links -----------------------------------------------------------------------------------
def test_the_routes_files_workspace_wins_over_the_variable(bridge: Bridge) -> None:
    bridge.env = {"SLACK_WORKSPACE_URL": "https://env.slack.com/"}
    assert bridge.restart().channel.link("C1", "1.2") == "https://env.slack.com/archives/C1/p12"
    bridge.routes = 'workspace_url = "https://file.slack.com"\n' + route(bridge.tmp)
    link = bridge.restart().channel.link("C1", "3.4", "1.2")
    assert link == "https://file.slack.com/archives/C1/p34?thread_ts=1.2&cid=C1"


def test_without_a_workspace_there_is_no_link(bridge: Bridge) -> None:
    assert bridge.channel.link("C1", "1.2") == ""


@pytest.mark.parametrize(
    ("text", "key"),
    [
        (URL, (ALERTS, "1796199999.000001")),
        (
            f"<https://x.slack.com/archives/{ALERTS}/p1796199999000001>",
            (ALERTS, "1796199999.000001"),
        ),
        (f"{URL}?thread_ts=1796197110.755779&cid=C", (ALERTS, "1796197110.755779")),
        ("https://x.slack.com/archives/nada", None),
        ("hola", None),
    ],
)
def test_keys_and_permalinks_parse(text: str, key: tuple[str, str] | None, bridge: Bridge) -> None:
    """Rule: a permalink to a reply is its thread's item. One pasted from Slack has brackets."""
    assert bridge.channel.parse_link(text) == key


# --- reading -----------------------------------------------------------------------------------
def test_only_the_bridges_own_posts_name_the_session(bridge: Bridge) -> None:
    """Rule: an outsider's "<id> x" in the thread chose which session the operator's next reply
    went to. Control: the same text from the bridge does name it."""
    for author, named in ((STRANGER, False), (BOT_USER, True)):
        note = {"ts": "1.2", "user": author, "text": f"{SID[:8]} x"}
        bridge.slack.threads = {PARENT_TS: [{**OURS, "text": "7 sesiones"}, note]}
        found = bridge.channel.context(bridge.message(reply("haz deploy")))
        assert (SID[:8] in found.thread_hint) is named


def test_an_id_in_a_button_or_a_section_names_the_session(bridge: Bridge) -> None:
    """Rule: Slack's fallback text of a Block Kit post does not contain the id."""
    section = {"type": "section", "text": {"text": "en 0c10ced0"}}
    posts = [OURS, {"user": BOT_USER, "text": "", "blocks": [section, CARD, "raro"]}]
    bridge.slack.threads = {PARENT_TS: posts}
    hint = bridge.channel.context(bridge.message(reply("x"))).thread_hint
    assert SID in hint and "0c10ced0" in hint


def test_asking_only_for_the_owner_reads_one_message(bridge: Bridge) -> None:
    """Rule: in a watched channel it is asked for every reply whose event does not say."""
    bridge.slack.threads = {PARENT_TS: [OURS]}
    message = bridge.message(reply("x", parent_user_id=None))
    assert bridge.channel.context(message, owner_only=True).thread_owned is True
    bridge.channel.context(message)
    assert [int(c["limit"]) for c in bridge.slack.of("conversations.replies")] == [1, 50]


def test_history_reads_every_page_since_the_time(bridge: Bridge, slack: FakeSlack) -> None:
    slack.pages = [
        [{"ts": "2.0", "user": HUMAN, "text": "b"}],
        [{"ts": "1.0", "user": HUMAN, "text": "a"}, {}],
    ]
    found = bridge.channel.history(ALERTS, 1796000000.5)
    assert [(m.channel, m.id) for m in found] == [(ALERTS, "2.0"), (ALERTS, "1.0")]
    assert slack.of("conversations.history")[0]["oldest"] == "1796000000.500000"


def test_a_slack_error_names_the_call(bridge: Bridge) -> None:
    bridge.slack.failing = {"chat.postMessage"}
    with pytest.raises(Exception, match="chat_postMessage: scripted_failure"):
        bridge.channel.post(CONTROL, "x")


def test_an_unbound_plugin_reads_no_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: being installed costs nothing: no file, no environment, no keyring."""
    monkeypatch.setattr(config_mod, "load", lambda *_: pytest.fail("read its configuration"))
    idle = SlackChannel()
    assert idle.parse_link("x") is None and idle.mention("U") == "<@U>"
    with pytest.raises(RuntimeError, match="not bound"):
        _ = idle.core
