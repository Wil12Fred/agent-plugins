---
name: placing-agent-work
description: >
  Use before creating a worktree, a working note, a task file for a delegated session or a cache
  for a sandboxed one, in Claude Code or Codex, and when a delegated session is refused its folder.
  Says where each goes: worktrees in the repository's `.claude/worktrees/`, notes and caches in its
  `.work/` under the agent's name, both ignored by git, and state a fresh session needs in the repository
  itself. Do not use to decide what a repository's rules are (read its AGENTS.md), or for branch
  and merge strategy (`integration-patterns`).
---

# Placing agent work

Every session, Claude Code or Codex, interactive or started by another, puts its work in the same
places. A worktree anywhere else is one the next session cannot find, a delegated engine may refuse,
and a cleanup may delete.

## The layout

| What | Where | In git |
|---|---|---|
| A worktree: one branch, one change | `<repo>/.claude/worktrees/<name>/` | ignored |
| Drafts, task files for delegated sessions, logs | `<repo>/.work/<agent>/` | ignored |
| Caches of a sandboxed session (`UV_CACHE_DIR`, `npm_config_cache`) | `<repo>/.work/<agent>/cache/` | ignored |
| What a fresh session must know: pending work, plans, decisions | the repository: its specs, its roadmap | committed |
| Throwaway files of this one session | the session's scratchpad | outside |

The repository's own tools skip both folders (`agentctl detect`, `rules`, `portable`, `strays`, `css`):
a worktree is a second copy of the project, and a cache is its dependencies.

Add both folders to the repository's `.gitignore` once:

```gitignore
.claude/worktrees/
.work/
```

## Why these places

- **`.claude/worktrees/` is Claude Code's own default** for `--worktree` and its worktree tool,
  which resume and clean up from there; its documentation says to ignore the folder
  (code.claude.com/docs/en/worktrees).
- **It is inside the repository**, so it is inside a folder the engines already trust. A session
  manager that starts a Codex session in a folder its engine trusts, "or one inside it", refuses a
  scratchpad: Codex would stop at a trust question nobody is there to answer.
- **It survives** a reboot and a new session, and `git worktree list` finds it. A scratchpad changes
  path with every session.
- **The price: two sets of rules.** A session in a nested worktree also loads the `CLAUDE.md` of
  every folder above it, so the checkout's, from whatever branch it has out. Keep the checkout
  on the main branch, and when a branch changes a rule, say in the task that the worktree's
  version wins.
- **Not Codex's own `$CODEX_HOME/worktrees`**: it is outside the repository, and the Codex app keeps
  only the latest fifteen (developers.openai.com/codex/app/worktrees).
- **Not `.agents/`** for notes: Codex reads skills from `.agents/skills`, so files there can be taken
  for instructions.
- **State is not a note.** What `.work/` holds may be deleted at any time without loss; anything a
  later session must act on goes where it is reviewed and versioned.

## A session in a sandbox

Codex in `workspace-write` can write only its workspace:

- Point its caches into `.work/<agent>/cache/`; it cannot write `~/.cache` or `~/.npm`.
- A worktree has no `.venv`: build one inside it (`uv sync`, with `UV_CACHE_DIR` under `.work`).
  Never the shared checkout's interpreter: its packages are installed from the checkout's own
  sources, so tests run there exercise the checkout, not the change. Confirm with
  `python -c 'import pkg; print(pkg.__file__)'`, which must print a path inside the worktree.
  Never link the checkout's `.venv` into a worktree either: a sync there reinstalls every
  package of the shared environment from the worktree.
- **It cannot commit in a worktree**: the repository's `.git` is read-only to it. The orchestrator
  reviews the change and commits it. Measure this again when Codex changes; it is a setting of the
  sandbox, not a law.

## A folder that is not a repository

Use the same layout, without `.gitignore`, and nothing there is versioned. Say so in its notes.

## Before you finish

- `git worktree list` shows each of your worktrees under `.claude/worktrees/`.
- Remove a worktree and its branch once the change has landed: `git worktree remove <path>`, then
  `git branch -d <branch>`. `-d` refuses an unmerged branch; read why before using `-D`.
- Nothing under `.work/` is something a later session needs and cannot find elsewhere.
