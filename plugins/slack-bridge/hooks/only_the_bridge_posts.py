#!/usr/bin/env python3
"""PreToolUse hook: only the bridge's own tools may write to Slack.

A session handed a Slack thread must answer through the bridge (`slack_reply`, `slack_edit`):
same identity as the route, the grounding check, and the bridge sees what was said. Any other
Slack integration available to the session — an account connector, another plugin's server —
posts as someone else, often with a footer saying so, and skips the check. A skill can ask for
that; only a hook can refuse it.

Reading through another integration is allowed: it changes nothing. A tool is a *Slack write*
when its server or name mentions Slack and a word of its name says it changes something
(send, post, schedule, reply, edit, update, create, delete, add, upload, react, draft). The
bridge's own server is recognised by name (`slackbridge`, `slack-bridge`, `slack_bridge`).

Reads the hook payload on stdin; prints a deny decision, or nothing. Never fails closed on a
malformed payload: a broken hook must not stop every tool call.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

BRIDGE = re.compile(r"slack[-_]?bridge", re.IGNORECASE)
SLACK = re.compile(r"slack", re.IGNORECASE)
WRITE = frozenset(
    {"send", "post", "schedule", "reply", "edit", "update", "create", "delete", "remove"}
    | {"add", "upload", "react", "draft", "complete"}
)
"""Whole words of a tool name that mean it changes something; `get_reactions` only reads."""


def decide(tool_name: str) -> str | None:
    """The reason to deny ``tool_name``, or ``None`` to let it through."""
    if not tool_name.startswith("mcp__") or not SLACK.search(tool_name):
        return None
    server, _, tool = tool_name[len("mcp__") :].partition("__")
    if BRIDGE.search(server):
        return None
    if not WRITE & {w.lower() for w in re.split(r"[_\W]+", tool)}:
        return None
    return (
        f"{tool_name} writes to Slack outside the bridge. Answer through the bridge's own "
        "tools (slack_reply / slack_edit): they post as the route's identity and run the "
        "grounding check. If they are not available in this session, say so and stop."
    )


def main() -> int:
    try:
        payload: Any = json.load(sys.stdin)
        tool_name = str(payload.get("tool_name") or "")
    except (ValueError, AttributeError):
        return 0
    reason = decide(tool_name)
    if reason is not None:
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            },
            sys.stdout,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
