"""The read-only MCP server: what it runs, what it refuses, and that a refusal sends nothing."""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
from typing import Any

import httpx
import pytest
from opscore.errors import ValidationError

from slackctl import client, mcp_server, methods

DOC: dict[str, Any] = {
    "swagger": "2.0",
    "paths": {
        "/chat.postMessage": {
            "post": {
                "description": "Sends a message to a channel.",
                "parameters": [
                    {"name": "channel", "in": "formData", "type": "string", "required": True},
                    {"name": "text", "in": "formData", "type": "string"},
                ],
            }
        },
        "/conversations.history": {
            "get": {
                "description": "Fetches a conversation's history of messages.",
                "parameters": [{"name": "channel", "in": "query", "required": True}],
            }
        },
    },
}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, str]]]:
    """A fake Slack: every request is recorded and answered with two pages; nothing leaves."""
    requests: list[tuple[str, dict[str, str]]] = []

    def transport(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        requests.append((url.rsplit("/", 1)[-1], data))
        more = {} if "cursor" in data else {"response_metadata": {"next_cursor": "c2"}}
        page = [len(requests)]
        return httpx.Response(200, json={"ok": True, "messages": page, **more})

    monkeypatch.setattr(methods, "table", lambda **k: methods.Table(methods.methods(DOC)))
    monkeypatch.setattr(
        mcp_server,
        "_slack",
        lambda identity, app="": client.Slack(f"tok-{identity}{app}", transport=transport),
    )
    return requests


def _call(name: str, values: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    payload, is_error = mcp_server.call(name, values)
    return json.loads(payload), is_error


def test_a_write_method_is_refused_and_points_to_the_channel_tools(sent: list[Any]) -> None:
    """Rule: slack_api_call runs only methods that read; a write is refused before any token
    is read or request made, and the refusal names where writes go. Control: a read of the
    same channel goes through."""
    for name in ("chat.postMessage", "chat-post-message", "canvases.create"):
        envelope, is_error = _call(
            "slack_api_call", {"method": name, "args": {"channel": "C1", "text": "hi"}}
        )
        assert is_error and envelope["error"] == "GuardError", name
        assert "slack_reply" in envelope["detail"] and "--confirm-prod-write" in envelope["detail"]
    assert sent == []
    envelope, is_error = _call(
        "slack_api_call", {"method": "conversations.history", "args": {"channel": "C1"}}
    )
    assert not is_error and envelope["data"]["messages"] == [1]
    assert sent == [("conversations.history", {"channel": "C1"})]


def test_a_read_goes_through_and_pages_are_followed_only_when_asked(sent: list[Any]) -> None:
    """Rule: `paginate` follows the cursor and joins the results; without it, one call. The
    identity picks the token, and a non-text argument is sent JSON-encoded."""
    values = {"method": "conversations-history", "args": {"channel": "C1", "limit": 2}}
    envelope, _ = _call("slack_api_call", {**values, "paginate": True, "as": "bot"})
    assert envelope["data"]["messages"] == [1, 2] and envelope["data"]["pages"] == 2
    assert sent[1] == ("conversations.history", {"channel": "C1", "limit": "2", "cursor": "c2"})
    sent.clear()
    envelope, _ = _call("slack_api_call", values)
    assert len(sent) == 1 and "pages" not in envelope["data"]


def test_an_undescribed_reading_method_is_sent_with_a_warning(sent: list[Any]) -> None:
    """Rule: Slack's document is old, so a dotted name it lacks still runs when it reads,
    and the answer says it was not described. (canvases.create, above, is the control.)"""
    envelope, is_error = _call("slack_api_call", {"method": "canvases.sections.lookup"})
    assert not is_error and "warning" in envelope["data"]
    assert [m for m, _ in sent] == ["canvases.sections.lookup"]


@pytest.mark.parametrize(
    ("name", "values", "error"),
    [
        ("slack_api_call", {"method": "post-mesage"}, "NotFoundError"),
        ("slack_api_describe", {"method": "nothing"}, "NotFoundError"),
        ("slack_api_call", {"method": "conversations.history", "confirm": True}, "ValidationError"),
        (
            "slack_api_call",
            {"method": "conversations.history", "args": {"token": "x"}},
            "ValidationError",
        ),
        ("slack_api_call", {"method": "conversations.history", "as": "admin"}, "ValidationError"),
        ("slack_api_call", {}, "ValidationError"),
        ("slack_post", {"method": "chat.postMessage"}, "ValidationError"),
    ],
)
def test_an_unknown_name_is_an_error_not_a_call(
    sent: list[Any], name: str, values: dict[str, Any], error: str
) -> None:
    """Rule: an unknown method, tool or argument, a token passed as an argument, or an
    identity that is not user or bot is answered with what is wrong, and nothing is sent.
    The reads above are the control."""
    envelope, is_error = _call(name, values)
    assert is_error and envelope["error"] == error, envelope
    assert sent == []


def test_list_and_describe_say_what_reads(sent: list[Any]) -> None:
    """Rule: each listed method says whether it reads, and `writes` keeps only writes.
    Control: the unfiltered list holds both."""
    everything, _ = _call("slack_api_list", {})
    assert {row["reads"] for row in everything["data"]["methods"]} == {True, False}
    writes, _ = _call("slack_api_list", {"writes": True})
    assert [row["name"] for row in writes["data"]["methods"]] == ["chat.postMessage"]
    shown, _ = _call("slack_api_describe", {"method": "chat.postMessage"})
    assert shown["data"]["reads"] is False and shown["data"]["args"][0]["name"] == "channel"
    assert sent == []


def test_the_entry_point_serves_it_for_the_host() -> None:
    """Rule: mcp-hub finds the server as `slack-api` in `agent_plugins.mcp`, and it loads."""
    from importlib.metadata import entry_points

    [point] = [p for p in entry_points(group="agent_plugins.mcp") if p.name == "slack-api"]
    assert point.value == "slackctl.mcp_server:hosted"
    assert point.load()() is not None


def test_the_server_answers_over_stdio() -> None:
    """Rule: a client speaking the protocol sees every tool, each marked read-only."""
    server = subprocess.Popen(
        [sys.executable, "-m", "slackctl", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**os.environ},
    )

    def ask(message: dict[str, Any]) -> dict[str, Any]:
        assert server.stdin and server.stdout
        server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        server.stdin.flush()
        if "id" not in message:
            return {}
        ready, _, _ = select.select([server.stdout], [], [], 20)
        assert ready, "the server did not answer"
        return dict(json.loads(server.stdout.readline()))

    try:
        ask(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "t", "version": "0"},
                },
            }
        )
        ask({"method": "notifications/initialized"})
        answer = ask({"id": 2, "method": "tools/list", "params": {}})
    finally:
        server.kill()
        server.wait()
    tools = answer["result"]["tools"]
    assert {t["name"] for t in tools} == set(mcp_server.BY_NAME)
    assert all(t["annotations"]["readOnlyHint"] for t in tools)


SMUGGLED = (
    "chat.postMessage#.list",
    "chat.postMessage?x=.list",
    "chat.postMessage/x.list",
    "chat.postMessage .list",
    "chat.postMessage%23.list",
    "../chat.postMessage.list",
)


@pytest.mark.parametrize("name", SMUGGLED)
def test_a_name_that_is_not_a_method_name_is_refused_everywhere(sent: list[Any], name: str) -> None:
    """Rule: a method name is dotted segments of letters, digits and underscores. A `#` or
    `?` was dropped or moved by the HTTP client, so `chat.postMessage#.list` was classed as a
    read (its last part) and posted. Refused by the table, by the tool, and by the client
    itself before it builds a URL. Control: a well-formed undescribed read is sent."""
    with pytest.raises(ValidationError, match="not a Slack method name"):
        methods.Table(methods.methods(DOC)).get(name)
    envelope, is_error = _call("slack_api_call", {"method": name})
    assert is_error and envelope["error"] == "ValidationError", envelope
    with pytest.raises(ValidationError, match="not a Slack method name"):
        client.Slack("t", transport=lambda *a: pytest.fail("sent")).call(name, {}, reads=True)
    assert sent == []
    envelope, is_error = _call("slack_api_call", {"method": "canvases.sections.lookup"})
    assert not is_error and [m for m, _ in sent] == ["canvases.sections.lookup"]


@pytest.mark.parametrize(
    "name",
    [
        "files.getUploadURLExternal",
        "oauth.access",
        "oauth.v2.access",
        "oauth.v2.exchange",
        "oauth.token",
        "openid.connect.token",
        "apps.someday.access",
    ],
)
def test_a_method_named_like_a_read_that_mints_or_reserves_is_a_write(
    sent: list[Any], name: str
) -> None:
    """Rule: the class of a method comes from its name, and some names lie: these reserve an
    upload or hand out a token. They are writes, so the tool refuses them. Control: names that
    share a verb and really read stay reads."""
    assert not methods.Method(name).reads
    envelope, is_error = _call("slack_api_call", {"method": name})
    assert is_error and envelope["error"] == "GuardError"
    assert sent == []
    for read in ("files.getInfo", "team.accessLogs", "auth.test", "users.info"):
        assert methods.Method(read).reads, read


def test_a_thread_is_read_from_a_link_and_only_by_who_may_read(sent: list[Any]) -> None:
    """Rule: the app-level and configuration tokens manage the app; no tool offers them."""
    link = "https://example.slack.com/archives/C1/p1712345678000100"
    data, is_error = _call("slack_thread", {"link": link})
    assert not is_error and data["data"]["channel"] == "C1"
    method, args = sent[0]
    assert method == "conversations.replies" and args["ts"] == "1712345678.000100"
    sent.clear()
    for who in ("app", "config"):
        data, is_error = _call("slack_thread", {"link": link, "as": who})
        assert is_error and sent == []
