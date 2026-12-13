# sdlc

15 skills about delivering software through tickets and merge requests. This is method, not
vendor documentation: where a step rests on a published practice or standard, the reference
says which one and cites its public page with the day it was read. Each `SKILL.md` holds the
decisions and traps; `references/` holds the sourced facts.

| Skill | Answers |
|---|---|
| `intaking-a-ticket` | from a raw ticket to a placed, estimated one: snapshot, reproduce or locate, read data read-only, gaps and questions, estimate; when to split, when to escalate |
| `requesting-a-merge-request-review` | who reviews: the ticket's project, not the repository; one reviewer at a time; the fallback; a rework asks again; related merge requests to one reviewer; names only in the repository's team document |
| `reviewing-a-merge-request` | the repository's own review flow first, else its own law plus a default rubric; severity by the origin of each finding; edge cases of touched inputs; the note |
| `reconstructing-an-incident` | blameless postmortem and timeline, evidence order, correlation by id, trigger against root cause, impact against a baseline, remediation by owner |
| `iso-quality-model` | the ISO/IEC 25010:2023 product-quality and ISO/IEC 25012 data-quality characteristics, as names a review or a gate can cite |

## Spec-driven development: one command per phase

In Claude Code `/sdlc:sdd-plan`, in Codex `$sdlc:sdd-plan`, or ask for it in plain words. Nothing is installed in
the repository: the result of each phase is Markdown in `specs/<change>/`.

| Command | Leaves | From |
|---|---|---|
| `sdd-constitution` | the rules in one home, and the block in `AGENTS.md` that makes every session follow them | Spec Kit |
| `sdd-explore` | a verdict: go, not yet or drop. A file only if asked | OpenSpec, Spec Kit's `assess` |
| `sdd-specify` | `spec.md` | both |
| `sdd-clarify` | answers written into `spec.md` | Spec Kit |
| `sdd-plan` | `plan.md` | both |
| `sdd-tasks` | `tasks.md` | both |
| `sdd-checklist` | `checklists/<area>.md`: is the spec well written? | Spec Kit |
| `sdd-analyze` | a report, no files: documents against each other, then code against the spec | both |
| `sdd-implement` | code, ticked tasks, evidence | both |
| `sdd-archive` | the living documentation up to date and the spec closed | OpenSpec |

The usual path is specify, plan, tasks, implement, archive; a small bug needs only specify, implement and
archive. The others are used when the change deserves them. The user approves the spec: no command does.
A repository that already uses Spec Kit or OpenSpec keeps that tool's own commands. Each skill's
`references/origin.md` says what was taken, what was left out and where to read the original. What the three
ship, side by side, and what was left for later: [`docs/sdd-comparison.md`](docs/sdd-comparison.md).

`[ours]` marks this plugin's own method; what is not marked is the cited source's published
statement, rewritten rather than quoted. A published page changes without notice: a reference
is a dated reading, not a guarantee.

Evidence quality, review convergence, design review and debt ratchets are not repeated here.
They belong to `agent-toolkit`: `verifying-a-claim`, `closing-a-review-loop`,
`design-patterns` with the `design-reviewer` subagent, and `measuring-technical-debt`. The
skills here link to them by name.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
