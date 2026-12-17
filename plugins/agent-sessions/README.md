# agent-sessions (plugin)

What a session started by [`agent-sessions`](../../apps/agent-sessions) needs to know about the work it
is handed. The app is the session manager; this plugin is what the **session** loads. It names no
channel and no engine: the channel's own plugin (for example [`slack-bridge`](../slack-bridge)) covers
how to answer.

Two skills:

| Skill | Answers |
|---|---|
| `working-a-dispatched-item` | what an item is, the statuses a session records and when, naming a sub-agent as handler, why an item arrives twice |
| `talking-to-other-sessions` | finding, messaging and starting other sessions, of this engine or another, and what a message from one is worth |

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

It also connects `sessions`, at `/sessions/mcp`: `agents_list`, `sessions_list`, `session_last`,
`session_send` and `session_start`, so that a Claude Code session and a Codex one can talk. Nothing
is configured per session: the hub recognises the caller by the process that holds the connection,
so it must run on the same Linux machine. Who may do what is in the
[app's README](../../apps/agent-sessions#sessions-talking-to-sessions-mcp).

- Claude Code: `AGENT_SESSIONS_TALK_MCP_URL`, default `http://127.0.0.1:8766/sessions/mcp`.
- Codex: `tool_timeout_sec` is 330, as an answer may be waited for up to 300 seconds.

## Questions answered from elsewhere

In Claude Code, a hook (`hooks/keep_question.py`) keeps the questions of an open `AskUserQuestion`
form in `$XDG_STATE_HOME/claude-sessions/forms/<session>.json`, readable by its owner only, until
they are answered. Claude Code itself often writes them down only later, and without them an app can
say that a session asks something but not what. `agent-sessions sessions answer` answers the form.
Codex does not load this hook.

Not shipped yet: a hook that tells the session its route and item at start.
