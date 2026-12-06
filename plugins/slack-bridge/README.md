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

- **The MCP server** (`slackbridge mcp`) is still configured by the session manager when it launches
  a worker, because its environment (token, grounding check) is the deployment's.
- **A hook refusing other Slack integrations** comes next. In Codex a plugin hook only runs once the
  user trusts it in `/hooks`, so the skill states the rule too.
