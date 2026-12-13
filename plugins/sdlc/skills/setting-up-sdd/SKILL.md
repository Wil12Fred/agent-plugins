---
name: setting-up-sdd
description: >
  Use when a repository should start working spec-first, or when its spec habits were never
  written down: looks at what it already has, settles one home for the principles (the
  constitution), one for specs and one rule for finished specs, then writes a short block in
  AGENTS.md and the spec, plan and task templates, after showing them. Installs no tool. Do
  not use for one change in a repository that already has its convention
  (`adapting-spec-driven-development`), nor to install Spec Kit or OpenSpec (their own docs).
---

# Setting up spec-driven development in a repository

A skill is read when a task matches it; `AGENTS.md` is read in every session. So a convention
that lives only in this plugin is followed only sometimes. This procedure leaves it **written in
the repository**, in as few lines as possible. Everything here is **[ours]** except what
[`references/constitution.md`](references/constitution.md) cites.

## 1. Look before deciding

| Look for | If it is there |
|---|---|
| `.specify/`, `openspec/` | the repository chose a tool: keep its layout and commands, and only fill what is missing |
| `specs/`, `docs/specs/`, an ADR folder | that is the home of specs; do not add a second |
| `AGENTS.md`, `CLAUDE.md`, `CONSTITUTION.md`, `CONTRIBUTING.md` | where rules live today; note any rule written in two of them |
| a ticket key in branch names and commits | one folder per ticket; otherwise one per topic |

Say what was found, with paths. If a convention is already written, report its gaps and stop
at what the user asks to change.

## 2. Settle four things

Propose one answer for each, from what was found. Ask only when the repository does not
decide it.

1. **Principles.** Few rules: `AGENTS.md`. Many, or a repository on Spec Kit:
   `.specify/memory/constitution.md`, read at the gates, with `AGENTS.md` saying when. One home,
   versioned either way: [`references/constitution.md`](references/constitution.md).
2. **Folder.** `specs/<TICKET>-<short-name>/` with tickets, `specs/<topic>/` without.
3. **Finished specs.** Recommended: what is still useful moves to the README or `docs/`, and
   the spec is deleted; git keeps it. Keep it as a dated record instead when others cite it by
   path (a ticket's case file, an audit).
4. **Language** of specs: the one the repository's documents use.

## 3. Show, then write

Show the exact text and the files it goes to, and write them once the user agrees:

- the block of [`templates/agents-block.md`](templates/agents-block.md), filled in, in
  `AGENTS.md` (or the file the repository uses instead). Merge it with a section that already
  covers this; never leave two;
- [`templates/spec.md`](templates/spec.md), [`templates/plan.md`](templates/plan.md) and
  [`templates/tasks.md`](templates/tasks.md), copied to `specs/_templates/`, so that people and
  agents without this plugin have them too.

`CLAUDE.md` does not need its own copy: it imports the file with `@AGENTS.md`.

Do not write principles on the repository's behalf. List the rules it already states, and leave
the rest to its owner: an invented principle is later enforced as if somebody had decided it.

## 4. Check it

- Every path in the block exists, and no rule is now in two files.
- Nothing ignores the new files: `git check-ignore -v <path>` prints nothing. An unanchored
  `memory/` line in `.gitignore` hides `.specify/memory/` as well.
- Write the next real change with it. A convention no change has used is a proposal.

Committing is the user's decision.
