# Spec-driven development: Spec Kit, OpenSpec and this plugin

What each one ships, what was taken from it, and what was left out on purpose. For deciding, not for
following: the method is in the `sdd-*` skills, and each one's `references/origin.md` has its detail.

Read on 2026-12-13 from the source, without running either tool: Spec Kit `425e9b1` (1.5.1.dev0), OpenSpec
`2881824` (2.4.1), this plugin 0.5.0. Both change every week: check a row again before relying on it.
"Not found" means it was looked for in the repository and not seen.

## What each one ships

Neither of the two is a Claude Code or Codex plugin. Each is a command-line program that writes its
skills into the project.

| Piece | Spec Kit | OpenSpec | This repository |
|---|---|---|---|
| Phase commands (as skills) | 9, plus 15 in bundled extensions | 12; the default profile has 6 | 10, `sdd-*` |
| Other delivery skills | bugs, git, GitHub issues (the extensions) | not found | 5 in this plugin: tickets, merge request review and who reviews, incidents, ISO quality |
| Subagents | not found | not found | 3 in `agent-toolkit`: `repo-auditor`, `design-reviewer`, `research-analyst` |
| Agent hooks | an extension may declare them (`events`) | not found | 1 in `agent-toolkit` (session registry), 1 in `slack-bridge` |
| Actions before or after a phase | yes, `hooks` of an extension | yes, `lifecycle` in `openspec/config.yaml` | none |
| MCP server | `specify mcp`: experimental, read-only, about its own installation | not found | `agentctl mcp`: read-only, about the repository; nothing about specs |
| Terminal program | `specify` | `openspec` | `agentctl`; nothing about specs |
| Validating specs in CI | not found (`specify check` looks at the installed tools) | `openspec validate`, with `--strict` | none |
| Templates | files, replaceable in layers | files of a schema, replaceable | inside each skill |
| Chained phases | workflows, with approval gates | not found | none |
| Community catalogue | extensions, presets, workflows, bundles | example schemas | none |
| What it leaves in the project | `.specify/`, `specs/`, its skills | `openspec/`, its skills | `specs/` and a few lines in `AGENTS.md` |

## Command by command

| Phase | Spec Kit | OpenSpec | Here |
|---|---|---|---|
| Set up the repository | `specify init` | `openspec init` | none: nothing to install |
| Principles | `constitution` | not found | `sdd-constitution` |
| Explore | `assess-*` (extension, five commands) | `explore` | `sdd-explore` |
| Specify | `specify` | `propose` writes every document at once; `new`, `continue` and `ff` go by steps | `sdd-specify` |
| Clarify | `clarify` | inside `explore` and `propose` | `sdd-clarify` |
| Plan | `plan` | `design.md`, inside `propose` | `sdd-plan` |
| Tasks | `tasks` | `tasks.md`, inside `propose` | `sdd-tasks` |
| Test the requirements | `checklist` | not found | `sdd-checklist` |
| Compare the documents | `analyze` | `openspec validate`, structure only | `sdd-analyze` |
| Build | `implement` | `apply-change` | `sdd-implement` |
| Compare the code | `converge`, which adds tasks | `verify-change` | `sdd-analyze`, which only reports |
| Change an open spec | `specify` again | `update-change` | `sdd-clarify`, `sdd-specify` |
| Close | not found | `sync-specs`, `archive-change`, `bulk-archive-change` | `sdd-archive` |
| Learn it | documentation | `onboard` | the plugin's README |

## What is only here

- The size of the documents depends on the change: a small bug has no plan and no tasks.
- Criteria are copied as they were given, and proposed ones are marked.
- Each criterion ends with its test and its evidence, with the commit it was measured on.
- A test is seen failing before the code. Spec Kit leaves tests optional.
- A finished spec can be deleted after its content moves to the living documentation.

## Not copied, and why

| What | Why |
|---|---|
| An installer | the skills carry their templates, and `sdd-constitution` writes the only lines a repository needs |
| Bug commands | `sdd-specify` and `sdd-implement` have a short path for a bug |
| Git commands, actions between phases | they create branches and commits by themselves; here the user or the repository's rule decides |
| A subagent for `analyze` | Spec Kit tried it and took it out: the report is too long for it to pay off |
| An MCP server like `specify mcp` | it describes layers of templates that do not exist here |
| Workflows, presets, schemas | much to maintain for few specs |
| Living specs by domain | the README and `docs/` do that job; `sdd-archive` uses living specs where a repository has them |

## Left for later

| Idea | When it would pay off |
|---|---|
| `agentctl specs --check`: a spec with no status, a criterion with no row of evidence, a finished one not closed. For CI | after the convention is used in two or more repositories, if those mistakes do appear |
| The same over MCP: which changes are open and what each one lacks | when a repository has so many specs that reading them costs too much. Its layout has to be recognised first |
| `tasks.md` to tickets, with `jiractl` or `gitlabctl` | when somebody copies tasks by hand more than once |

## Sources

- <https://github.com/github/spec-kit>: `templates/commands/`, `extensions/`, `docs/overview/mcp.md`,
  `docs/extensions/api.md`
- <https://github.com/Fission-AI/OpenSpec>: `skills/`, `docs/cli.md`, `docs/supported-tools.md`,
  `src/core/project-config.ts`
