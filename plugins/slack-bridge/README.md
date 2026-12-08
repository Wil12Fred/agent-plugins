# slack-bridge (plugin)

What an agent session needs to work a Slack thread that [`agent-sessions`](../../apps/agent-sessions)
handed it through the [`slack-bridge`](../../apps/slack-bridge) channel. The app is the service; this
plugin is what the **session** loads.

One skill:

| Skill | Answers |
|---|---|
| `replying-in-a-watched-slack-thread` | which tool reads and which posts, `answer` vs `ask` vs `escalate`, the sources an answer is checked against, editing a reply |

## Claude Code and Codex

The same `skills/` directory serves both: `.claude-plugin/plugin.json` for Claude Code and
`.codex-plugin/plugin.json` for Codex. Codex reads this repository's
`.claude-plugin/marketplace.json` as well, so one catalogue lists the plugin for both.

Not shipped yet, and why:

- **The MCP server** (`slack-bridge mcp`) is still configured by the session manager when it launches
  a worker, because its environment (token, grounding check) is the deployment's.

## Hook (Claude Code)

`hooks/only_the_bridge_posts.py` is a `PreToolUse` hook: on any Slack server other than the
bridge's own (an account connector, another plugin), only reads pass; every other call is denied
with the reason and the bridge's tools to use instead. The bridge is recognised by exact server
name (`slackbridge`, `slack-bridge`, `slack_bridge`, mcp-hub's `slack`, `plugin_slack-bridge_*`).
A malformed payload lets the call through: a broken hook must not stop every tool.

**Load this plugin only in the sessions the bridge hands threads to** (`claude --plugin-dir`), not
user-wide: in an ordinary session it would deny the user's own Slack connector. It sees MCP tools
only; a `curl` to Slack's API is not judged.

Verified end to end: with a stand-in server exposing `slack_read_thread` and `slack_send_message`,
Claude Code ran the read and the hook denied the send (the send's evidence file was never written).

Codex does not get the hook: it uses `${CLAUDE_PLUGIN_ROOT}`, and a Codex plugin hook only runs once
the user trusts it in `/hooks`. The skill states the same rule for both.
