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

The plugin connects the session to `item_get` and `item_set`, served by `mcp-hub` from the
`agent-sessions` package (entry point `items`, at `/items/mcp`; `agent-sessions mcp` serves the
same over stdio). The tools apply the rule `items set` applies.

- Claude Code reads `.mcp.json`: `AGENT_SESSIONS_MCP_URL`, default `http://127.0.0.1:8766/items/mcp`.
- Codex reads `.codex-mcp.json`, with the URL written out: Codex does not expand `${VAR:-default}`.
  Another hub address means editing that file, or `codex --config mcp_servers.agent-sessions.url=…`.

Not shipped yet: a hook that tells the session its route and item at start.
