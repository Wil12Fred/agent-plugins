# What a plugin repository can ship to Claude Code and to Codex

Status: **analysis, closed**. It records what was measured. Its next step was taken: every
plugin carries a Codex manifest (#26, #30). Generating `.codex/agents/*.toml` from the
Claude subagents (consequence 3) was a candidate and is not built.

```yaml
verified_at: 2026-12-06
claude_code: 2.1.337
codex_cli: 0.174.0
```

Re-check before relying on any row: both tools move fast, and three of the rows
below contradicted the first answer given from memory.

## How it was measured

Only a side effect counts as evidence: a file the hook wrote, the output of
`codex mcp list`, or an unguessable name (`zebra-quartz-skill`,
`walrus-tango-agent`) appearing in the tool list. **The model's own "yes, it
ran" does not count** — in one run it answered yes for a hook that had written
nothing.

Each probe used a throwaway plugin and marketplace in a temporary directory, and
the user configuration was restored from a copy afterwards.

## Components a plugin can carry

| Component | Claude Code plugin | Codex plugin | Codex, per project (no plugin) |
|---|---|---|---|
| Skills `skills/<x>/SKILL.md` | yes | yes *(probed)* | yes, `.agents/skills/` *(probed)* |
| MCP servers `.mcp.json` | yes | yes *(probed)* | yes, `.codex/config.toml` in a trusted project *(probed with `codex mcp list`)*; or `codex --config mcp_servers.<n>.…` per launch |
| Commands `commands/*.md` | yes (docs prefer skills) | become skills named `<plugin>:source-command-<name>` *(probed)* | — use skills |
| Subagents `agents/` | yes, `.md`; plugin agents ignore `permissionMode` | **no** *(probed twice; not in the docs)* | yes, `.codex/agents/*.toml` in a trusted project *(probed)*, or `~/.codex/agents/` |
| Hooks `hooks/hooks.json` | yes | documented, **but skipped until the user trusts them in `/hooks`** *(probed: untrusted hook did not run)* | `.codex/hooks.json`, same trust requirement *(probed: did not run untrusted)* |
| LSP `.lsp.json` | yes | no | — |
| Output styles, workflows, themes and monitors (experimental), `bin/` on `PATH` | yes | no | — |

## Marketplace, install and activation

| | Claude Code | Codex |
|---|---|---|
| Catalogue | `.claude-plugin/marketplace.json` | `.agents/plugins/marketplace.json`; **the CLI also accepts `.claude-plugin/marketplace.json`** *(probed)* |
| Manifest | `.claude-plugin/plugin.json` (optional; only `name` is required) | `.codex-plugin/plugin.json`, or the portable root `plugin.json` |
| Install | `claude plugin install <p>@<mkt>` | `codex plugin add <p>@<mkt>`, cached under `~/.codex/plugins/` |
| Scope | user, project or local | **user only** |
| Enable per project | `.claude/settings.json`: `extraKnownMarketplaces` + `enabledPlugins`, applied once the folder is trusted | **does not work in 0.174**: `[plugins."<p>@<mkt>"] enabled = true` in the project's `.codex/config.toml` loaded nothing in three probes (repo marketplace only; marketplace registered but not installed; installed and disabled for the user) |
| Repo marketplace auto-discovery | via `extraKnownMarketplaces` | `.agents/plugins/marketplace.json` in the repo was **not** discovered *(probed)* |
| What project config needs | the folder trusted | `trust_level = "trusted"` for that exact path in `~/.codex/config.toml` — **not inherited from a parent directory** *(probed)*, a `-c` override is not enough — and hooks approved once in `/hooks` |

Neither tool reads skills or configuration from a **parent** directory of the
project. A folder of repositories cannot share one `.claude/` or `.codex/`.

## Layout that serves both

```
repo/
├── .claude-plugin/marketplace.json        # Codex reads this one too
└── plugins/<name>/
    ├── .claude-plugin/plugin.json
    ├── .codex-plugin/plugin.json          # "skills": "./skills/", "mcpServers": "./.mcp.json", "hooks": "./hooks/hooks.json"
    ├── skills/  .mcp.json  hooks/         # shared (hooks need trust in Codex)
    └── agents/  commands/  .lsp.json      # Claude only; commands turn into skills in Codex
```

## Consequences for this repository

1. **Claude Code**: enable the plugins per project through the project's
   `.claude/settings.json`, not through user settings.
2. **Codex**: a plugin can only be enabled per user, so a plugin that must stay
   within some projects cannot be a Codex plugin. Per project, ship the same
   pieces as project files instead: `.agents/skills/`, `.codex/config.toml`
   (MCP), `.codex/agents/*.toml`, `.codex/hooks.json` — with the path trusted and
   the hooks approved once.
3. **Subagents** must exist twice for Codex: `agents/*.md` for Claude and a
   generated `.codex/agents/*.toml` per project. Generating one from the other is
   a candidate for `agentctl`.
4. A session manager that launches Codex can pass MCP servers per launch
   (`codex --config`), so nothing has to be global.

## Open questions

- `--dangerously-bypass-hook-trust` was not probed (blocked in this
  environment). Whether a managed launch should use it is a decision, not a
  measurement.
- Whether a later Codex release honours project-level `[plugins]` enablement.

## Sources

- Claude Code plugins reference — https://code.claude.com/docs/en/plugins-reference
- Claude Code plugin marketplaces — https://code.claude.com/docs/en/plugin-marketplaces
- Claude Code settings — https://code.claude.com/docs/en/settings
- Codex plugins — https://learn.chatgpt.com/docs/plugins
- Packaging a Codex plugin — https://developers.openai.com/plugins/build/plugins
- Codex hooks — https://learn.chatgpt.com/docs/hooks
- Codex subagents — https://developers.openai.com/codex/subagents
