"""Only the bridge's own tools may write to Slack from a session it handed a thread."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "only_the_bridge_posts.py"
_spec = importlib.util.spec_from_file_location("only_the_bridge_posts", HOOK)
assert _spec and _spec.loader
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


@pytest.mark.parametrize(
    "tool",
    [
        "mcp__claude_ai_Slack__slack_send_message",
        "mcp__claude_ai_Slack__slack_schedule_message",
        "mcp__claude_ai_Slack__slack_send_message_draft",
        "mcp__claude_ai_Slack__slack_add_reaction",
        "mcp__other-slack__post_message",
        "mcp__slack-tools__chat_postMessage",
        "mcp__x__sendSlackMessage",
        "mcp__claude_ai_Slack__slack_pin_message",
        "mcp__claude_ai_Slack__slack_invite_to_channel",
        "mcp__slackbridge-fork__slack_reply",
        "mcp__claude_ai_Slack__slack_update_list_record",
        "mcp__claude_ai_Slack__slack_add_list_comment",
        "mcp__other-slack__set_status",
        "mcp__other-slack__invite_members",
    ],
)
def test_rule_a_slack_write_outside_the_bridge_is_denied(tool: str) -> None:
    """Rule: the failure this exists for — an answer posted through an account connector,
    under another identity and without the grounding check."""
    assert hook.decide(tool) is not None


@pytest.mark.parametrize(
    "tool",
    [
        "mcp__slackbridge__slack_reply",
        "mcp__slackbridge__slack_edit",
        "mcp__slack__slack_reply",
        "mcp__slack_bridge__slack_edit",
        "mcp__plugin_slack-bridge_slack__slack_reply",
        "mcp__claude_ai_Slack__slack_read_thread",
        "mcp__claude_ai_Slack__slack_search_public",
        "mcp__claude_ai_Slack__slack_get_reactions",
        "mcp__jira__add_comment",
        "Bash",
    ],
)
def test_control_the_bridge_reads_and_other_services_pass(tool: str) -> None:
    """Control: the bridge itself, reading anywhere, and non-Slack tools are not touched."""
    assert hook.decide(tool) is None


def test_the_hook_speaks_the_pretooluse_protocol() -> None:
    """Run as Claude Code runs it: JSON on stdin, a deny decision on stdout, exit 0."""
    out = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": "mcp__claude_ai_Slack__slack_send_message"}),
        capture_output=True,
        text=True,
        check=True,
    )
    decision = json.loads(out.stdout)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    passed = subprocess.run(
        [sys.executable, str(HOOK)], input="not json", capture_output=True, text=True, check=True
    )
    assert passed.stdout == ""
