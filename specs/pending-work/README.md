# Pending work

Status: idea

Each row tracks a proposal independently. Use `idea`, `todo`, `in-progress`,
`done`, or `canceled`. Mark a proposal `in-progress` on its implementation
branch. The row on main tracks the proposal's status on main.

| Branch | Status | Scope and reference |
| --- | --- | --- |
| `bookkit-audio-manifest-progress` | idea | Write an atomic audio manifest after each item, mark it complete at the end, and build contiguous parts independently. See the [BookKit audio guide](../../apps/bookkit/README.md). |
| `bookkit-percent` | idea | Apply narration replacements to audience views and speech checks, and improve spoken numbers, symbols, and code. See the [BookKit spec](../bookkit/README.md). |
| `bookkit-worker` | idea | Define the agent, launch profile, and prompt for the worker that owns BookKit. See [Agents and workers](../agents-and-workers/README.md). |
| `codex/rows` | idea | Share one transcript-tail read per Claude listing row across activity, forms, permissions, mode, and context while preserving the returned fields. See the [Claude sessions package](../../apps/claude-sessions/README.md). |
| `feat/alternative-covered` | in-progress | Declare which primary-engine restrictions an alternative covers externally, validate the declaration, and report it when selecting the alternative. See the [Agent Sessions guide](../../apps/agent-sessions/README.md). |
| `feat/app-channel-activity` | idea | Expose turn activity, describe the running turn when a key is busy, and let clients follow it. See the [App Channel contract](../app-channel/README.md). |
| `feat/starting-a-repository` | idea | Add a skill for choosing the audience and language of a repository and writing its initial rules and docs. See the [agent toolkit](../../plugins/agent-toolkit/README.md). |
| `feat/where-agents-work` | idea | Add a skill that locates worktrees, local notes, delegated task files, and caches. See the [agent toolkit](../../plugins/agent-toolkit/README.md). |
| `finish/slack-scope` | idea | Complete per-client session and event scoping and reconcile the changes with main. See the [Sessions API guide](../../apps/sessions-api/README.md) and the separate [Agent Store proposal](../agent-store/README.md). |
| `spec/session-sandbox` | idea | Define per-session isolation, approval boundaries, and how permissions carry across supported engines. |
| `workers/agent-plugins` | idea | Define the repository maintainer's worker profile and responsibilities. See [Agents and workers](../agents-and-workers/README.md). |
| `workers/agent-sessions` | idea | Define the coordinator worker's responsibilities for the shared checkout and sessions. See [Agents and workers](../agents-and-workers/README.md). |
| `workers/sessions-app` | idea | Define the Sessions app worker profile and its ownership. See the [Sessions app spec](../sessions-app/README.md). |
