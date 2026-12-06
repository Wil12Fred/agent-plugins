# agent-sessions (plugin)

What a session started by [`agent-sessions`](../../apps/agent-sessions) needs to know about the work it
is handed. The app is the session manager; this plugin is what the **session** loads. It names no
channel and no engine: the channel's own plugin (for example [`slack-bridge`](../slack-bridge)) covers
how to answer.

One skill:

| Skill | Answers |
|---|---|
| `working-a-dispatched-item` | what an item is, the statuses a session records and when, naming a sub-agent as handler, why an item arrives twice |

## Claude Code and Codex

The same `skills/` directory serves both: `.claude-plugin/plugin.json` for Claude Code and
`.codex-plugin/plugin.json` for Codex, listed once in this repository's
`.claude-plugin/marketplace.json`, which Codex reads too.

## MCP

`.mcp.json` connects the session to `item_get` and `item_set` at `http://127.0.0.1:8766/items/mcp`,
served by `mcp-hub` from the `agent-sessions` package (entry point `items`; `agent-sessions mcp`
serves the same over stdio). Both Claude Code and Codex read it; the URL is written out because
Codex does not expand `${VAR:-default}`. The tools apply the rule `items set` applies.

Not shipped yet: a hook that tells the session its route and item at start.
