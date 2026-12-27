# Agents and workers

Status: **implemented** (#33, #34) except item 4 of "What changes here". Measured on Claude Code 2.1.337 and Codex 0.174.0, 2026-12-07.

## The rule

Three levels, each owning one thing:

| Level | What it is | Owns | May exist without the level above |
|---|---|---|---|
| **agent** | a profile: who the session is | prompt, tools, MCP servers by capability, skills, hooks, model | yes — an agent opened by hand, or called as a subagent, needs no worker |
| **worker** | an agent run as a service | engine, how many instances, how each is named, terminal, working directory, what the engine cannot take from an agent | no — every worker names exactly one agent |
| **session** | one running instance of a worker | its own name (`<worker>-<key>`) and conversation | — |

A **route** (a channel's rule in `slack-bridge`, or any other channel plugin) names a
**worker**, never an agent. When the worker has one instance, that instance receives the
channel. Uniqueness is the session manager's job: neither engine has a native
"one running instance of this agent".

Several workers may use the same agent (the same profile on Claude Code and on Codex, or with
different instance counts). Several sessions of one worker run side by side, each with its own
name.

## Where each level lives

The agent is written **once, in a neutral format the project owns**, and translated to each
engine at launch. Writing it into `.claude/agents/` or `~/.codex/` would bind the project to one
engine's layout.

```
agents/                    one folder per agent — the only place an agent is written
  reviewer/
    agent.toml             name, description, MCP servers by capability, skills, one table per engine
    prompt.md              the prompt, as Markdown
    settings.json          optional: permission rules (allow/deny), which an agent file cannot carry
  routes.toml              the session manager's file: agents_dir, [mcp_servers], [profile.*] workers
```

**One folder, not two.** A worker is an agent with more restrictions, not another kind of
thing: its restrictions (tools, permission rules, strict MCP servers) are the agent's, and
what only the service adds — instances, engine, terminal, channel — is a few keys in the
session manager's routes file, which names the agent. A project that runs no session manager
has no routes file and loses nothing. Nothing is written into `.claude/` or `~/.codex/`, and
nothing there is versioned: each engine's own folder is that machine's state.

## How a worker is launched

The session manager reads the worker, loads its agent and passes it **at launch** — nothing is
written into `.claude/` or `~/.codex/`.

| Engine | Launch | Notes |
|---|---|---|
| Claude Code | `claude --agents '<JSON>' --agent <agent> --name <session> --permission-mode <mode> [--settings <file>] [--strict-mcp-config] [--plugin-dir <dir>]` | `--agents` takes the JSON inline; per `claude --help`, a **file** path is accepted only with `--print` (not measured) |
| Codex | `codex -c developer_instructions=… \| -c model_instructions_file=<path> -c mcp_servers.<name>.url=… [-c …]` | or a `--profile <name>` file the manager generates under `$CODEX_HOME`; the overrides were measured with `codex exec` only, not in an interactive session |

### What the engines apply from the agent — measured

Each row was run with a throwaway agent in a scratch repository, and checked by its effect
(a codeword in the answer, a file the command or hook created), not by the model's own account.

**Claude Code, `--agents '<JSON>' --agent X`, main session:**

| Agent field | Applied | Evidence |
|---|---|---|
| prompt | ✅ | the agent's codeword is answered |
| `mcpServers`, inline definition | ✅ | its tools are listed under the agent's server name |
| `mcpServers` with `--strict-mcp-config --mcp-config <empty>` | ✅ kept | strict drops the project's servers, **not the agent's** |
| `--append-system-prompt-file` with an agent | ✅ appended | both codewords are answered |
| `hooks` | ✅ | the `PreToolUse` hook's marker file was created |
| `tools: [Read]` | ✅ | `Bash` could not run |
| `permissionMode: plan` | ❌ **ignored** | the command ran; the worker keeps passing `--permission-mode` |

**Codex `exec`:**

| Key | Applied |
|---|---|
| `-c developer_instructions="…"` | ✅ |
| `-c model_instructions_file="<path>"` | ✅ |
| `-c experimental_instructions_file=…` | ❌ no longer read |

### What stays with the worker

- the permission mode (Claude ignores the agent's);
- `settings.json` in the agent's folder is passed as `--settings` unless the worker names
  another, so the agent keeps its own permission rules;
- fine-grained permission rules: `permissions.allow/deny` exist only in a settings file, and
  per the Subagents page an agent's `disallowedTools: Bash(git push *)` removes **all** of
  `Bash` (documented, not measured here);
- `--strict-mcp-config` and `--plugin-dir`, which have no agent field;
- instances, naming, terminal and working directory.

## MCP servers are named by capability

The agent lists the servers it needs by what they do (`slack`, `tracker`, `items`), and the
deployment maps each name to an implementation. Tool names reach prompts, permissions and skills
as `mcp__<server>__<tool>`; naming the server after its implementation means every one of those
must be rewritten when the implementation changes.

## What changes here

1. `agent-sessions`: a worker table with `agent =`; routes name workers; the existing
   `[profile.*]` keeps working during the move.
2. `claude-sessions`: build the `--agents` JSON from the agent folder and launch with `--agent`.
3. `codex-sessions`: translate the same agent into `-c` overrides.
4. *Not built:* a command that opens an agent by hand the same way, without the session manager.

## Open questions

- The two unmeasured claims above: `--agents <file>` outside `--print`, and Codex `-c`
  overrides in an interactive session.

- Whether a Claude agent's `skills` field preloads anything when given through `--agents`.
  Measured 2027-01-01 with a one-turn probe (`claude -p --plugin-dir <agent-toolkit> --agents
  '{"probe": {..., "skills": [<name>]}}' --agent probe`): with `verifying-a-claim` and with
  `agent-toolkit:verifying-a-claim` alike, the session had the skill's one-line description and
  not its body. No launch yet showed a body preloaded, so there is no control and neither form
  is known to work; until one does, a profile's prompt tells it to load its skills itself.
- Whether `model_instructions_file` replaces Codex's base instructions or adds to them; the
  measurement above shows only that the text arrives.
- ~~The neutral `agent.toml` schema itself.~~ Settled: `opscore.agentprofile` refuses unknown keys,
  and the Codex package reports what it cannot take per session.

## Sources

- [Claude Code — Subagents](https://code.claude.com/docs/en/sub-agents) (frontmatter, `--agent`, the `agent` setting, plugin agents ignore `hooks`, `mcpServers` and `permissionMode`), 2026-12-07
- [Claude Code — CLI reference](https://code.claude.com/docs/en/cli-reference) (`--agents`, `--strict-mcp-config`, `--plugin-dir`), 2026-12-07
- [Claude Code — Permissions](https://code.claude.com/docs/en/permissions), 2026-12-07
- [Codex — Advanced configuration](https://developers.openai.com/codex/config-advanced) (profiles as `<name>.config.toml` since 0.134), 2026-12-07
