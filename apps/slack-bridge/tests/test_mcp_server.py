"""The MCP tools: their names and schemas, and where they may act."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import ALERTS, CONTROL, HUMAN, Bridge
from gateway import routes

from slackbridge import mcp_server
from slackbridge.mcp_server import Access, _editable_reply, _thread_parent


class FakeThread:
    def __init__(self, messages: list[dict[str, str]]) -> None:
        self.messages = messages

    def replies(self, _channel: str, _ts: str, *, limit: int) -> list[dict[str, str]]:
        return self.messages[:limit]


def access(bridge: Bridge) -> Access:
    return Access(bridge.channel.config, routes.watched(bridge.core.settings, "slack"))


def test_the_tools_and_their_schemas_are_a_contract() -> None:
    """Rule: a worker's configuration and permissions name them."""
    assert {t["name"]: sorted(t["schema"]["properties"]) for t in mcp_server.TOOLS} == {
        "slack_read_thread": ["channel", "limit", "thread_ts"],
        "slack_read_channel": ["channel", "limit", "oldest"],
        "slack_reply": ["channel", "text", "thread_ts"],
        "slack_edit": ["channel", "message_ts", "text"],
    }


def test_reply_requires_a_top_level_parent() -> None:
    with pytest.raises(ValueError, match="top-level thread parent"):
        _thread_parent(FakeThread([{"ts": "1.2", "thread_ts": "1.1"}]), "C1", "1.2")  # type: ignore[arg-type]


def test_a_parent_that_already_has_replies_is_a_parent() -> None:
    """Rule: Slack puts ``thread_ts == ts`` on a parent once it has replies."""
    parent = {"ts": "1.1", "thread_ts": "1.1"}
    assert _thread_parent(FakeThread([parent]), "C1", "1.1") == parent  # type: ignore[arg-type]


def test_edit_rejects_the_parent_message() -> None:
    with pytest.raises(ValueError, match="only thread replies"):
        _editable_reply(FakeThread([{"ts": "1.1", "user": "U1"}]), "C1", "1.1", "U1")  # type: ignore[arg-type]


def test_edit_rejects_someone_elses_reply() -> None:
    other = [{"ts": "1.2", "thread_ts": "1.1", "user": "U2"}]
    with pytest.raises(ValueError, match="not posted by this account"):
        _editable_reply(FakeThread(other), "C1", "1.2", "U1")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "tool", ["slack_read_thread", "slack_read_channel", "slack_reply", "slack_edit"]
)
@pytest.mark.parametrize("channel", ["D0PRIVATE", CONTROL, ""])
def test_tools_refuse_a_channel_no_route_watches(routed: Bridge, tool: str, channel: str) -> None:
    """Rule: they use the operator's own token and are driven by a session that reads untrusted
    text; any private thread the operator can see was readable through them."""
    args = {"channel": channel, "thread_ts": "1.1", "message_ts": "1.1", "text": "x"}
    with pytest.raises(ValueError, match="not watched"):
        mcp_server._call(tool, args, access(routed))
    assert routed.slack.calls == []


def test_a_channel_of_another_channel_plugin_is_not_watched(routed: Bridge) -> None:
    """Rule: the guard asks the gateway for Slack's routes, not for anybody's."""
    routed.routes = routed.routes + 'via = "chat"\n'
    assert not access(routed.restart()).watched(ALERTS)


def test_a_watched_channel_is_served_as_the_operator(routed: Bridge) -> None:
    routed.slack.threads = {"1.1": [{"ts": "1.1", "user": HUMAN, "text": "hola"}]}
    allowed = access(routed)
    read = mcp_server._call("slack_read_thread", {"channel": ALERTS, "thread_ts": "1.1"}, allowed)
    assert read["parent"]["text"] == "hola"
    args: dict[str, Any] = {"channel": ALERTS, "thread_ts": "1.1", "text": "va"}
    assert mcp_server._call("slack_reply", args, allowed)["ts"]
    assert {identity for _, identity, _ in routed.slack.calls} == {"xoxp"}


def test_an_unknown_tool_is_an_error(routed: Bridge) -> None:
    with pytest.raises(ValueError, match="unknown MCP tool"):
        mcp_server._call("slack_other", {"channel": ALERTS}, access(routed))


def test_a_hosted_server_has_the_commands_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: shared or alone, the same token and the same channels."""
    from slackbridge import mcp_server as hosting

    marker = object()
    monkeypatch.setattr(hosting, "access", lambda: marker)
    monkeypatch.setattr(hosting, "build_server", lambda allowed: allowed)
    assert hosting.hosted() is marker


def test_read_channel_lists_the_latest_messages_with_their_reply_counts(routed: Bridge) -> None:
    """Rule: the worker can see what was asked in a watched channel without a thread ts
    (2026-12-04: it had to be handed every message to know it existed)."""
    routed.slack.pages = [
        [
            {"ts": "1796000002.000000", "user": HUMAN, "text": "segunda", "reply_count": 3},
            {"ts": "1796000001.000000", "user": HUMAN, "text": "primera"},
        ]
    ]
    read = mcp_server._call(
        "slack_read_channel",
        {"channel": ALERTS, "limit": 500, "oldest": "1796000000.000000"},
        access(routed),
    )
    assert [(m["text"], m["reply_count"]) for m in read["messages"]] == [
        ("segunda", 3),
        ("primera", 0),
    ]
    method, _token, sent = routed.slack.calls[-1]
    assert method == "conversations.history"
    assert sent["limit"] == 100 and sent["oldest"] == "1796000000.000000"


def test_read_channel_refuses_an_oldest_that_is_not_a_timestamp(routed: Bridge) -> None:
    """Rule: a malformed bound is refused before any call, not sent to Slack."""
    with pytest.raises(ValueError, match="not a Slack timestamp"):
        mcp_server._call(
            "slack_read_channel", {"channel": ALERTS, "oldest": "ayer"}, access(routed)
        )
    assert routed.slack.calls == []


def test_read_channel_lists_only_messages_a_thread_can_be_opened_from(routed: Bridge) -> None:
    """Rule: a reply also sent to the channel, or a join notice, is not a top-level message;
    passing its ts to slack_reply fails, so it is not listed."""
    routed.slack.pages = [
        [
            {
                "ts": "1796000003.000000",
                "user": HUMAN,
                "text": "eco",
                "thread_ts": "1796000001.000000",
                "subtype": "thread_broadcast",
            },
            {
                "ts": "1796000002.000000",
                "user": HUMAN,
                "text": "se unió",
                "subtype": "channel_join",
            },
            {
                "ts": "1796000001.000000",
                "user": HUMAN,
                "text": "pregunta",
                "thread_ts": "1796000001.000000",
                "reply_count": 2,
            },
        ],
        [],
    ]
    read = mcp_server._call("slack_read_channel", {"channel": ALERTS}, access(routed))
    assert [m["text"] for m in read["messages"]] == ["pregunta"]
    assert read["has_more"] is True


@pytest.mark.parametrize("oldest", [None, "", "1796000000"])
def test_read_channel_accepts_an_unset_or_whole_second_oldest(
    routed: Bridge, oldest: object
) -> None:
    """Control for the refusal above: null means unset; Slack accepts whole seconds."""
    read = mcp_server._call(
        "slack_read_channel", {"channel": ALERTS, "oldest": oldest, "limit": None}, access(routed)
    )
    assert read["messages"] == [] and read["has_more"] is False
    assert routed.slack.calls[-1][2]["limit"] == 20
