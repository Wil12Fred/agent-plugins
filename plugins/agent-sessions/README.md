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

Not shipped yet: an MCP tool to record an item's status, replacing the `items set` command line the
handed-over message carries today, and a hook that tells the session its route and item at start.
