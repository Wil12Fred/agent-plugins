---
name: choosing-connectors-and-apps
description: >
  Use when asked which connectors, apps or plugins a Claude Code or Codex session can use, how
  to switch one on or off in a project, why one is missing, or how to make sessions start with
  only what ships with the tool. Lists what the account offers, shows what the project loads
  and gives the exact setting for one. Do not use to write an MCP server or a plugin
  (`authoring-skills-and-subagents`), or to judge whether one is safe to install
  (`vetting-third-party-tooling`).
---

# Choosing connectors and apps

A **connector** (Claude Code, from the claude.ai account) and an **app** (Codex, from the ChatGPT
account) are the same idea: a service of the account that the agent may use. Both load in every
session unless something stops them. The setup this skill assumes: **off for the user, on in the
project that needs one.**

Measured on 2026-12-13 with Claude Code 2.1.346 and Codex 0.177.4. Both change often: if a setting
here does nothing, list again before concluding.

## Answering "what can I switch on?"

Run the script from the project; the list depends on the account, so never answer from memory:

```bash
python3 <this skill's folder>/scripts/session_loads.py      # --json for a program
```

It prints each connector with its URL and each app with its id, *on* or *off* here. To see the
connectors that are off it allows everything in `.claude/settings.local.json` for one listing and puts
the file back as it was. Show the list as a table, with what each service is for.

## Switching one on

Show the change, apply it after a yes, and say that the session must be restarted. Merge with what the
file already has. Both tools **ignore the project's file in silence when the folder is not trusted**:
opening the tool there once asks for it.

**Claude Code**, in the project's `.claude/settings.local.json`, the URL from the list:

```json
{ "allowedMcpServers": [ { "serverUrl": "https://mcp.example.com/*" } ] }
```

The script does the same for one connector: `--on <url>`, or `--off <url>` to take that entry out.

Two connectors may share a host: then give the whole URL instead of `/*`.

**Codex**, in the project's `.codex/config.toml`, the id from the list:

```toml
[features]
apps = true

[apps._default]
enabled = false

[apps.connector_example]
enabled = true
```

Without `[apps._default]` every app comes on. An app that is not in the list is first installed from
Codex's plugin catalogue, where its service asks for a sign-in: that is the user's step.

Switching off is removing the entry. Neither file should be committed: which services one person uses is
theirs. A plugin is switched on in the same two files, with `enabledPlugins` and `[plugins."<p>@<mkt>"]`.

## Off for the user

**Claude Code**, `~/.claude/settings.json`:

```json
{
  "allowedMcpServers": [
    { "serverUrl": "http://127.0.0.1:*/*" },
    { "serverUrl": "http://localhost:*/*" }
  ],
  "syncClaudeAiSkills": false
}
```

- The allowlists of user and project **add up**: that is what lets a project open one.
- It filters **every** MCP server, not only connectors. The two lines keep the ones on this machine. A
  server started by a command needs its own entry, `{ "serverCommand": ["program", "arg"] }`. `claude mcp add`
  refuses a server the lists do not let through, and calls it "enterprise policy": it is this list.
- `syncClaudeAiSkills` stops the account's skills. No way was found to bring them back in one project.

**Codex**, `~/.codex/config.toml`: `apps = false` and `remote_plugin = false` under `[features]`.

Copy each file before editing it. Sessions already open do not change.

## What does not do it

| Setting | Why not |
|---|---|
| `ENABLE_CLAUDEAI_MCP_SERVERS=false`, `disableClaudeAiConnectors` | all off, and a project cannot undo it |
| `deniedMcpServers` for the user | removes one everywhere; use it for a service nobody should use |
| `claude --settings '{"allowedMcpServers": …}'` | did not open a connector |
| `/mcp` in a session | per project, but it starts from *on*: nothing to choose while the allowlist stops them |

## If it still does not load

In this order: the folder is trusted; the session was restarted; the URL or id is the listed one; the
list shows it as needing a sign-in; a user setting from the table above turns everything off.

Sources, read 2026-12-13: Claude Code [MCP](https://code.claude.com/docs/en/mcp),
[allowlists](https://code.claude.com/docs/en/managed-mcp) and
[settings](https://code.claude.com/docs/en/settings-reference); Codex
[configuration](https://learn.chatgpt.com/docs/config-file/config-reference). What the pages do not say was
measured.
