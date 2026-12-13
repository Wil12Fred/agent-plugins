# The plugins

What each one holds is in the [root README](../README.md). This file is what applies to all of
them: where one ends and the next begins, and what each vendor loads.

## Where to split

A plugin is the unit a project switches on, so the boundary between two plugins is **where they
are activated**, not how many skills they hold.

- Do not split finer than activation: two skills always used in the same projects belong in the
  same plugin. A skill only costs its description until it is used.
- A plugin carries no project's knowledge. A skill is written from **public** documentation; how
  one organisation wires a technology stays in that organisation's repository.
- `agent-toolkit` is method for any repository; `sdlc` is how a change is specified, built and
  reviewed.
- Services of the machine (`apps/agent-sessions`, `apps/mcp-hub` and the like) are not plugins:
  no project switches them on. A plugin may hold the skills for the sessions they start.

## What each vendor loads

```yaml
verified_at: 2026-12-06
claude_code: 2.1.337
codex_cli: 0.174.0
```

Check again before relying on a row. *(probed)* means a side effect was seen: a file a hook
wrote, the output of `codex mcp list`, an unguessable name in the tool list. The model's own
"yes, it ran" does not count: in one run it said so of a hook that had written nothing.

| Component | Claude Code plugin | Codex plugin | Codex, per project (no plugin) |
|---|---|---|---|
| Skills | yes | yes *(probed)* | `.agents/skills/` *(probed)* |
| MCP servers | yes | yes *(probed)* | `.codex/config.toml` *(probed)*, or `codex --config mcp_servers.<n>.…` per launch |
| Commands | yes | become skills, `<plugin>:source-command-<name>` *(probed)* | use skills |
| Subagents | yes; they ignore `permissionMode` | **no** *(probed)* | `.codex/agents/*.toml` *(probed)* |
| Hooks | yes | skipped until trusted in `/hooks` *(probed)* | `.codex/hooks.json`, same trust *(probed)* |
| LSP, output styles, `bin/` | yes | no | no |

| | Claude Code | Codex |
|---|---|---|
| Catalogue | `.claude-plugin/marketplace.json` | `.agents/plugins/marketplace.json`; the CLI also accepts Claude's *(probed)* |
| Install scope | user, project or local | user only; switched on or off per project, below |
| Enable per project | `.claude/settings.json`: `extraKnownMarketplaces` and `enabledPlugins`, once the folder is trusted | the project's `.codex/config.toml`: `[plugins."<p>@<mkt>"]` with `enabled = true`, only if that exact path is trusted *(probed on 0.177.4, 2026-12-13; on 0.174.0 it loaded nothing)* |
| What project files need | the folder trusted | `trust_level = "trusted"` for that exact path, not inherited from a parent *(probed)*, and hooks approved once |

Neither reads skills or configuration from a **parent** directory of the project.

So, in both: install once, leave it off for the user and switch it on per project. In Codex:

```toml
# ~/.codex/config.toml
[plugins."sdlc@agent-plugins"]
enabled = false

[projects."/path/to/the/project"]   # the exact path; an untrusted project's file is ignored in silence
trust_level = "trusted"

# /path/to/the/project/.codex/config.toml
[plugins."sdlc@agent-plugins"]
enabled = true
```

- The project's value wins either way, also from its subfolders and its git worktrees.
- **`codex plugin add` writes `enabled = true` for the user again**, and it is also how an installed
  plugin is refreshed. Set it back to `false` afterwards.
- `codex debug prompt-input hi`, run in the project, shows the skills that load, with no model call.
- Account connectors and apps are not plugins, and have their own switches:
  [`choosing-connectors-and-apps`](agent-toolkit/skills/choosing-connectors-and-apps/SKILL.md).
- Probed with skills only, not with a plugin's MCP servers or hooks.

Sources, read 2026-12-06: Claude Code [plugins](https://code.claude.com/docs/en/plugins-reference),
[marketplaces](https://code.claude.com/docs/en/plugin-marketplaces) and
[settings](https://code.claude.com/docs/en/settings); Codex
[plugins](https://learn.chatgpt.com/docs/plugins),
[packaging](https://developers.openai.com/plugins/build/plugins),
[hooks](https://learn.chatgpt.com/docs/hooks) and
[subagents](https://developers.openai.com/codex/subagents).
