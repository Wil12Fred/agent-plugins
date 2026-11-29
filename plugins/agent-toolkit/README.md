# agent-toolkit

Eight skills and three subagents about **making an agent's claims checkable**, and
its code well structured. No project knowledge, no company knowledge, no host names, no ticket keys.

| | |
|---|---|
| `verifying-a-claim` | fourteen ways a check passes while proving nothing, and the thirteen questions to answer before writing "verified", "blocked" or "ready" |
| `authoring-skills-and-subagents` | command vs skill vs subagent; writing a `description` that routes; turning "must not edit" into a guarantee; getting the thing loaded at all |
| `vetting-third-party-tooling` | never install a third-party MCP — clone, read, score 1-10, adapt or escalate |
| `verified-state-contract` | every claim about a live system carries the commit it was measured against, re-checked at the moment of use |
| `measuring-technical-debt` | the ratchet, which quality characteristic each signal erodes, and how a signal ends up unable to observe what it names |
| `integration-patterns` | ten symptoms of parallel branches and gates that push toward the wrong fix, each mapped to the established pattern, what not to do, and its source |
| `design-patterns` | before writing or restructuring code: the project's own design profile, or a default (MUST / SHOULD / AVOID with thresholds), and a catalog giving each pattern's signal, its over-engineering signal and a Python and TypeScript shape |
| `closing-a-review-loop` | why only a Stop hook cannot be forgotten, and six ways a convergence gate fails closed while its header says it fails open |
| `@agent-repo-auditor` | audits a repository against the rules it wrote for itself. No Write/Edit tools; Bash limited by instruction only (`permissionMode` is ignored for plugin agents) |
| `@agent-design-reviewer` | reviews a diff or a path against the effective design profile; ranked findings with file:line, rule id and the smallest fix, and an honest "no finding". No Write/Edit tools; Bash is limited by instruction only — Claude Code ignores `permissionMode` for plugin agents |
| `@agent-research-analyst` | evaluates external tooling by cloning and reading it. Never installs, never executes a candidate |

## Install

**`SKILL.md` is a cross-vendor standard**, so the eight skills run unmodified on
Claude Code, Codex CLI, Gemini CLI and Cursor. The *packaging* is what differs.

**Claude Code** — the plugin, which carries the skills *and* the three subagents:

```bash
claude plugin marketplace add https://<host>/<user>/agent-plugins.git
claude plugin install agent-toolkit@agent-plugins      # user scope: every project
```

**Codex CLI and Gemini CLI** — symlink the skills; both read `~/.agents/skills/`,
so one link covers both:

```bash
mkdir -p ~/.agents/skills
for s in skills/*/; do ln -sfn "$PWD/$s" ~/.agents/skills/"$(basename "$s")"; done
```

Codex also reads `~/.codex/skills/` if you prefer to keep them separate, and
accepts an optional `agents/openai.yaml` inside a skill folder for its own UI
metadata. None is required — the skills work without one.

**What does not port:** the three subagents. `permissionMode`, `tools` and
`isolation` are Claude Code frontmatter, and Codex has its own agent mechanism
with its own format. The skills are the portable half; the subagents are not.

## The MCP server

Installing the plugin also gives you `agentctl`, a read-only MCP server with two
tools. They exist because they were prose inside the auditor's prompt first: a
model asked "does this repository do spec-driven development?" answers
confidently either way, while a filesystem check answers with a path or with
nothing.

| Tool | Answers |
|---|---|
| `repo_detect` | which practices this repository has adopted, each with the paths that prove it |
| `repo_strays` | which executables sit outside the code directory, and which are declared exceptions rather than nobody's decision |

**Every tool is read-only because every command is.** There is no
`--allow-writes` to grant and no write path to guard — a stronger property than
a guarded write, and a cheaper one to verify.

Standalone, without the plugin:

```bash
uvx --from plugins/agent-toolkit agentctl detect .
uvx --from plugins/agent-toolkit agentctl strays .   # exits 7 when anything is undeclared
```

## The agent registry

Several long-lived sessions on one machine hand work to each other with
`SendMessage` by session name. None of them knows the others, and a message to
a name nobody holds — or that two sessions hold — is lost without an error. The
registry is the map, written once by the project:

```toml
# <project>/.claude/agents.toml — full example: examples/agents.toml
version = 1
project = "example-shop"

[[session]]
name = "coordinator"                       # unique; the SendMessage address
role = "Holds the plan and hands each task to its owner."
cwd = "."                                  # relative to the project (parent of .claude/)
policy = "ensure"                          # ensure | verify | manual
start = "claude --name coordinator"
owns = ["the plan"]
never = ["writes feature code"]
handoff_to = ["api-worker"]                # must be declared in this file
subagents = ["repo-auditor", "agent-toolkit:*"]   # names or globs
notes = "optional"
```

`name`, `role`, `cwd`, `policy` and `start` are required; the lists default to
empty. `ensure` means a supervisor keeps the session up, `verify` that it is only
checked and reported, `manual` that a person starts it when needed.

| Command | Does |
|---|---|
| `agentctl registry validate <file>` | strict: unknown keys, duplicate names, dangling or self `handoff_to`, missing required keys — every error at once, each naming its field. Exit 5 |
| `agentctl registry render <file>` | Markdown: a section per session, the hand-off graph, each subagent with the `description` from its definition (`.claude/agents/` in the session's cwd, user agents, installed plugins, `--plugin-dir`) |
| `agentctl registry status <file>` | each declared session `alive` / `missing` / `duplicate-name`, plus live sessions inside the project that are `alive-but-undeclared`. Exit 7 when an `ensure` or `verify` session is missing or duplicated |
| `agentctl registry context <file>` | the ≤ 60-line block the hook injects: who this session probably is and why, the map with live state, the hand-off convention |

**Liveness comes from `claude agents --json`, time-boxed to 3 s.** When `claude`
is not installed, times out, or answers in a shape not recognised (an array of
objects each with a string `name` and `cwd`), every session is `unknown` and
`status` exits 2 — never `missing` on a guess.

**The SessionStart hook** (`hooks/hooks.json`) looks for `$AGENT_REGISTRY_FILE`,
else `.claude/agents.toml` walking up from the session's cwd. No registry: no
output, exit 0, nothing paid. A registry: its `context` as
`hookSpecificOutput.additionalContext`. A named-but-missing or invalid registry:
one line saying so. It runs on the machine's `python3` (3.11 or later, for
`tomllib`) without the plugin's virtualenv — `agentctl.registry` imports only the
standard library, so a session start never waits on a dependency install — and
it always exits 0.

## Why it is a separate plugin

It was extracted from a repository whose other skills are all about one company's
product. A project that is not that company should not pay their context cost or
read their internals — so the split is by **how far a thing travels**.

Everything here is written to survive that extraction: no relative link leaves
this directory, and nothing inside names the company it came from. Moving it into
its own repository should be a `git mv` and a new marketplace entry.

## Where these came from

Every rule here is the residue of something that went wrong once — a green test
that measured zero, a gate wired to a signal nobody sends, a debt counter
structurally incapable of counting the debt it named. The examples in the skills
are generalised; the incidents that produced them stay in the repository this was
extracted from, which is the right place for evidence with ticket numbers on it.

That division is deliberate and worth keeping: **the skill is canonical for the
rule, the origin repository is canonical for what happened.**
