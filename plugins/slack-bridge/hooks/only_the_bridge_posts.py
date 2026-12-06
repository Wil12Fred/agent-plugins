#!/usr/bin/env python3
"""PreToolUse hook: only the bridge's own tools may write to Slack.

A session handed a Slack thread must answer through the bridge (`slack_reply`, `slack_edit`):
same identity as the route, the grounding check, and the bridge sees what was said. Any other
Slack integration available to the session — an account connector, another plugin's server —
posts as someone else, often with a footer saying so, and skips the check. A skill can ask for
that; only a hook can refuse it.

Reading through another integration is allowed: it changes nothing. On a server or tool whose
name mentions Slack and that is not the bridge's, only a tool whose verb — the first word of its
name after any `slack` — is a read (read, get, list, search, …; camelCase split) passes;
everything else is denied. The bridge's server is recognised by exact name (`slackbridge`, `slack-bridge`, `slack_bridge`, mcp-hub's `slack`, or
the plugin form `plugin_slack-bridge_*`).

Limits, on purpose: only MCP tools are seen (a `curl` to Slack's API is a deployment's own
sanctioned path and is not judged here), and a Slack server named without "slack" is not
recognised. Load this plugin in the sessions the bridge hands threads to (`--plugin-dir`), not
user-wide: in an ordinary session it would deny the user's own connector.

Reads the hook payload on stdin; prints a deny decision, or nothing. Never fails closed on a
malformed payload: a broken hook must not stop every tool call.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

BRIDGE_SERVERS = frozenset({"slackbridge", "slack-bridge", "slack_bridge", "slack"})
"""The bridge's own server names: its command's, the plugin's, and mcp-hub's (``/slack/mcp``)."""
SLACK = re.compile(r"slack", re.IGNORECASE)
READ = frozenset({"read", "get", "list", "search", "view", "find", "lookup", "fetch", "describe"})
"""Verbs that make a tool a read. Only the verb counts — the first word after any leading
``slack`` — so `update_list_record` or `set_status` is not a read because "list" or "status"
appears in it. Anything else on a Slack server that is not the bridge is a write."""


def _verb(name: str) -> str:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    words = [w.lower() for w in re.split(r"[_\W]+", spaced) if w]
    while words and words[0] == "slack":
        words.pop(0)
    return words[0] if words else ""


def _is_bridge(server: str) -> bool:
    return server in BRIDGE_SERVERS or server.startswith("plugin_slack-bridge_")


def decide(tool_name: str) -> str | None:
    """The reason to deny ``tool_name``, or ``None`` to let it through."""
    if not tool_name.startswith("mcp__") or not SLACK.search(tool_name):
        return None
    server, _, tool = tool_name[len("mcp__") :].partition("__")
    if _is_bridge(server):
        return None
    if _verb(tool) in READ:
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
