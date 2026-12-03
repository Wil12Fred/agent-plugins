from __future__ import annotations

import pytest
from conftest import make_config

from slackbridge import mcp_server
from slackbridge.mcp_server import _editable_reply, _thread_parent


class FakeSlack:
    def __init__(self, messages: list[dict[str, str]]) -> None:
        self.messages = messages

    def replies(self, _channel: str, _ts: str, *, limit: int) -> list[dict[str, str]]:
        return self.messages[:limit]


def test_reply_requires_a_top_level_parent() -> None:
    with pytest.raises(ValueError, match="top-level thread parent"):
        _thread_parent(FakeSlack([{"ts": "1.2", "thread_ts": "1.1"}]), "C1", "1.2")  # type: ignore[arg-type]


def test_edit_rejects_the_parent_message() -> None:
    with pytest.raises(ValueError, match="only thread replies"):
        _editable_reply(FakeSlack([{"ts": "1.1", "user": "U1"}]), "C1", "1.1", "U1")  # type: ignore[arg-type]


def test_edit_rejects_someone_elses_reply() -> None:
    with pytest.raises(ValueError, match="not posted by this account"):
        _editable_reply(
            FakeSlack([{"ts": "1.2", "thread_ts": "1.1", "user": "U2"}]),
            "C1",
            "1.2",
            "U1",
        )  # type: ignore[arg-type]


def test_a_parent_that_already_has_replies_is_a_parent() -> None:
    """Rule: Slack puts ``thread_ts == ts`` on a parent once it has replies."""
    parent = {"ts": "1.1", "thread_ts": "1.1"}
    assert _thread_parent(FakeSlack([parent]), "C1", "1.1") == parent  # type: ignore[arg-type]


@pytest.mark.parametrize("tool", ["slack_read_thread", "slack_reply", "slack_edit"])
@pytest.mark.parametrize("channel", ["D0PRIVATE", "C_TARGET", ""])
def test_tools_refuse_a_channel_no_route_watches(
    monkeypatch: pytest.MonkeyPatch, tool: str, channel: str
) -> None:
    """Rule: they use the operator's own token and are driven by a session that reads
    untrusted text; any private thread the operator can see was readable through them."""
    monkeypatch.setattr(mcp_server.SlackAPI, "user", lambda _c: pytest.fail("reached Slack"))
    config = make_config(user_token="xoxp-test")
    args = {"channel": channel, "thread_ts": "1.1", "message_ts": "1.1", "text": "x"}
    with pytest.raises(ValueError, match="not watched"):
        mcp_server._call(tool, args, config)


def test_a_watched_channel_is_served(monkeypatch: pytest.MonkeyPatch) -> None:
    class Config:
        def watched_channels(self) -> frozenset[str]:
            return frozenset({"C1"})

    fake = FakeSlack([{"ts": "1.1", "user": "U1", "text": "hola"}])
    monkeypatch.setattr(mcp_server.SlackAPI, "user", lambda _c: fake)
    out = mcp_server._call("slack_read_thread", {"channel": "C1", "thread_ts": "1.1"}, Config())  # type: ignore[arg-type]
    assert out["parent"]["text"] == "hola"
