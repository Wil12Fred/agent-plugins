"""The MCP tools: their names and schemas, and where they may act."""

from __future__ import annotations

from typing import Any

import pytest
from agent_sessions import routes
from conftest import ALERTS, CONTROL, HUMAN, Bridge, make_config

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
        "slack_reply": ["channel", "kind", "sources", "text", "thread_ts"],
        "slack_edit": ["channel", "kind", "message_ts", "sources", "text"],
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
    """Rule: the guard asks the session manager for Slack's routes, not for anybody's."""
    routed.routes = routed.routes + 'via = "chat"\n'
    assert not access(routed.restart()).watched(ALERTS)


def test_a_watched_channel_is_served_as_the_operator(routed: Bridge) -> None:
    routed.slack.threads = {"1.1": [{"ts": "1.1", "user": HUMAN, "text": "hola"}]}
    allowed = access(routed)
    read = mcp_server._call("slack_read_thread", {"channel": ALERTS, "thread_ts": "1.1"}, allowed)
    assert read["parent"]["text"] == "hola"
    args: dict[str, Any] = {"channel": ALERTS, "thread_ts": "1.1", "text": "va", "kind": "ask"}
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


def _checker(tmp_path: Any, verdict: dict[str, Any], code: int = 0) -> str:
    """A grounding check that records its stdin and answers ``verdict``."""
    import sys

    seen = tmp_path / "seen.txt"
    script = tmp_path / "check.py"
    script.write_text(
        "import json, sys\n"
        f"open({str(seen)!r}, 'w').write(' '.join(sys.argv[1:]) + '|' + sys.stdin.read())\n"
        f"print(json.dumps({verdict!r}))\n"
        f"sys.exit({code})\n"
    )
    return f"{sys.executable} {script}"


def _reply(routed: Bridge, check: str | None, **more: Any) -> dict[str, Any]:
    routed.slack.threads = {"1.1": [{"ts": "1.1", "user": HUMAN, "text": "pregunta"}]}
    allowed = Access(make_config(SLACK_REPLY_CHECK=check), access(routed).channels)
    args = {"channel": ALERTS, "thread_ts": "1.1", "text": "la respuesta"} | more
    return mcp_server._call("slack_reply", args, allowed)


def _posts(routed: Bridge) -> list[dict[str, Any]]:
    return [sent for method, _, sent in routed.slack.calls if method == "chat.postMessage"]


def test_an_answer_without_a_configured_check_is_refused(routed: Bridge) -> None:
    """Rule: unset is not "no check" — an answer with nothing to verify it is not posted."""
    from opscore.errors import ConfigError

    with pytest.raises(ConfigError, match="SLACK_REPLY_CHECK"):
        _reply(routed, None)
    assert _posts(routed) == []


@pytest.mark.parametrize("grounded", [False, "false", "no", 1, ["x"]])
def test_an_ungrounded_answer_is_not_posted(routed: Bridge, tmp_path: Any, grounded: Any) -> None:
    """Rule: only `grounded: true` passes — "false" is a truthy string, not a yes."""
    check = _checker(tmp_path, {"ok": True, "data": {"grounded": grounded, "reason": "no source"}})
    with pytest.raises(ValueError, match="ungrounded"):
        _reply(routed, check)
    assert _posts(routed) == []


def test_a_check_that_fails_to_run_refuses(routed: Bridge, tmp_path: Any) -> None:
    """Rule: a check that cannot judge is a refusal, not a pass."""
    with pytest.raises(ValueError, match="did not run"):
        _reply(routed, str(tmp_path / "missing-check"))
    assert _posts(routed) == []


@pytest.mark.parametrize("last_line", [True, None, ["x"]])
def test_a_verdict_that_is_not_an_object_refuses(
    routed: Bridge, tmp_path: Any, last_line: Any
) -> None:
    """Rule: a misconfigured checker is a refusal that says so, not an AttributeError."""
    with pytest.raises(ValueError, match="no verdict"):
        _reply(routed, _checker(tmp_path, last_line))
    assert _posts(routed) == []


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_check_is_unset(blank: str) -> None:
    """Rule: `reply_check = ""` in a file is unset, not a command named `--kind`."""
    from opscore.errors import ConfigError

    with pytest.raises(ConfigError, match="SLACK_REPLY_CHECK"):
        mcp_server._grounded(blank, "texto", [])


def test_the_thread_is_checked_before_the_slow_check(routed: Bridge, tmp_path: Any) -> None:
    """Rule: a reply to a ts that is not a parent fails fast, without running the check."""
    check = _checker(tmp_path, {"data": {"grounded": True}})
    routed.slack.threads = {}
    allowed = Access(make_config(SLACK_REPLY_CHECK=check), access(routed).channels)
    with pytest.raises(ValueError, match="top-level thread parent"):
        mcp_server._call(
            "slack_reply", {"channel": ALERTS, "thread_ts": "9.9", "text": "x"}, allowed
        )
    assert not (tmp_path / "seen.txt").exists()


def test_sources_with_spaces_reach_the_check_whole(routed: Bridge, tmp_path: Any) -> None:
    check = _checker(tmp_path, {"data": {"grounded": True}})
    _reply(routed, check, sources=["docs/Guía de pagos.md", "specs/X-1/README.md"])
    seen = (tmp_path / "seen.txt").read_text()
    assert "\ndocs/Guía de pagos.md\nspecs/X-1/README.md" in seen


def test_the_text_is_posted_as_written(routed: Bridge) -> None:
    """Rule: blank-checking does not strip what is posted (indentation is content)."""
    _reply(routed, "off", text="    línea indentada\n")
    assert [p["text"] for p in _posts(routed)] == ["    línea indentada\n"]


EDITABLE_REPLY = {"ts": "1.2", "thread_ts": "1.1", "user": HUMAN, "text": "un momento"}


def _edit(routed: Bridge, check: str | None, **more: Any) -> dict[str, Any]:
    routed.slack.threads = {"1.2": [EDITABLE_REPLY]}
    allowed = Access(make_config(SLACK_REPLY_CHECK=check), access(routed).channels)
    args = {"channel": ALERTS, "message_ts": "1.2", "text": "El cobro se procesó"} | more
    return mcp_server._call("slack_edit", args, allowed)


def _edits(routed: Bridge) -> list[dict[str, Any]]:
    return [sent for method, _, sent in routed.slack.calls if method == "chat.update"]


def test_an_edit_into_an_ungrounded_answer_is_refused(routed: Bridge, tmp_path: Any) -> None:
    """Rule: post `ask`, then edit into a claim — the edit is checked like a reply."""
    check = _checker(tmp_path, {"data": {"grounded": False}})
    with pytest.raises(ValueError, match="ungrounded"):
        _edit(routed, check)
    assert _edits(routed) == []


def test_an_edit_that_asks_is_not_checked(routed: Bridge) -> None:
    """Control: an edit that states no fact goes through without a check."""
    _edit(routed, None, kind="ask", text="¿me pasas el id de la sede?")
    assert len(_edits(routed)) == 1


def test_a_grounded_answer_is_posted_and_its_sources_are_not(routed: Bridge, tmp_path: Any) -> None:
    """Control: grounded passes; sources reach the check, never Slack."""
    check = _checker(tmp_path, {"ok": True, "data": {"grounded": True}})
    done = _reply(routed, check, sources=["specs/X-1/README.md"])
    assert done["kind"] == "answer"
    seen = (tmp_path / "seen.txt").read_text()
    assert seen.startswith("--kind answer|") and "specs/X-1/README.md" in seen
    assert [p["text"] for p in _posts(routed)] == ["la respuesta"]


@pytest.mark.parametrize("kind", ["ask", "escalate"])
def test_ask_and_escalate_are_not_checked(routed: Bridge, tmp_path: Any, kind: str) -> None:
    """Rule: asking for data or handing off states no fact, so nothing is verified."""
    _reply(routed, None, kind=kind)
    assert len(_posts(routed)) == 1


def test_off_posts_answers_unchecked(routed: Bridge) -> None:
    """Rule: three states — `off` is a deliberate choice, unlike unset."""
    _reply(routed, "off")
    assert len(_posts(routed)) == 1


@pytest.mark.parametrize(
    ("more", "message"),
    [
        ({"kind": "rumor"}, "kind must be"),
        ({"text": "  "}, "empty"),
        ({"text": "x" * 3501}, "3501"),
        ({"sources": "specs/X-1/README.md"}, "list of strings"),
        ({"kind": ["answer"]}, "kind must be"),
        ({"sources": ["a\nb"]}, "one line"),
    ],
)
def test_a_malformed_reply_is_refused_before_slack(
    routed: Bridge, more: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _reply(routed, "off", **more)
    assert routed.slack.calls == []


def test_a_failing_check_reports_what_it_said(routed: Bridge, tmp_path: Any) -> None:
    """Rule: exit 1 with only stderr is reported with that stderr, not "list index"."""
    import sys

    script = tmp_path / "fails.py"
    script.write_text("import sys\nprint('token expired', file=sys.stderr)\nsys.exit(1)\n")
    with pytest.raises(ValueError, match="exit 1.*token expired"):
        _reply(routed, f"{sys.executable} {script}")
    assert _posts(routed) == []


def test_a_check_that_overruns_is_killed_with_its_children(
    routed: Bridge, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a timeout kills the checker's whole process group, and refuses."""
    import os
    import sys
    import time

    monkeypatch.setattr(mcp_server, "CHECK_SECONDS", 1)
    pidfile = tmp_path / "child.pid"
    script = tmp_path / "hangs.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(ValueError, match="did not finish"):
        _reply(routed, f"{sys.executable} {script}")
    child = int(pidfile.read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        pytest.fail("the checker's child outlived the timeout")


def test_a_top_level_grounded_passes_beside_a_data_object(routed: Bridge, tmp_path: Any) -> None:
    """Rule: `grounded` or `data.grounded`, as documented — a `data` object does not hide it."""
    check = _checker(tmp_path, {"ok": True, "grounded": True, "data": {"citations": []}})
    _reply(routed, check)
    assert len(_posts(routed)) == 1


def test_an_overrun_check_whose_helper_escaped_the_group_still_returns(
    routed: Bridge, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a helper that called setsid keeps the pipes open; the call must not hang."""
    import sys
    import time

    monkeypatch.setattr(mcp_server, "CHECK_SECONDS", 1)
    script = tmp_path / "escapes.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],"
        " start_new_session=True)\n"
        "time.sleep(30)\n"
    )
    started = time.monotonic()
    with pytest.raises(ValueError, match="did not finish"):
        _reply(routed, f"{sys.executable} {script}")
    assert time.monotonic() - started < 15
