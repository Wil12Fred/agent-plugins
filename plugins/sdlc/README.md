# sdlc

7 skills about delivering software through tickets and merge requests. This is method, not
vendor documentation: where a step rests on a published practice or standard, the reference
says which one and cites its public page with the day it was read. Each `SKILL.md` holds the
decisions and traps; `references/` holds the sourced facts.

| Skill | Answers |
|---|---|
| `intaking-a-ticket` | from a raw ticket to a placed, estimated one: snapshot, reproduce or locate, read data read-only, gaps and questions, plan; when to split, when to escalate |
| `adapting-spec-driven-development` | what Spec Kit and OpenSpec each prescribe, mapped onto a ticket-driven repository without installing either; artifacts sized by ticket type; the plan checked against the constitution; acceptance criteria from the ticket only; criterion → test → evidence |
| `setting-up-sdd` | leaves the convention written in a repository: one home for the principles, one for specs, one rule for finished specs, a short block for `AGENTS.md` and three templates |
| `requesting-a-merge-request-review` | who reviews: the ticket's project, not the repository; one reviewer at a time; the fallback; a rework asks again; related merge requests to one reviewer; names only in the repository's team document |
| `reviewing-a-merge-request` | the repository's own review flow first, else its own law plus a default rubric; severity by the origin of each finding; edge cases of touched inputs; the note |
| `reconstructing-an-incident` | blameless postmortem and timeline, evidence order, correlation by id, trigger against root cause, impact against a baseline, remediation by owner |
| `iso-quality-model` | the ISO/IEC 25010:2023 product-quality and ISO/IEC 25012 data-quality characteristics, as names a review or a gate can cite |

## Starting in a repository

```
/sdlc:setting-up-sdd                      # Claude Code; in Codex, ask for the skill by name
```

It reads what the repository has, proposes, and writes only after showing it. From then on
`/sdlc:adapting-spec-driven-development` is the method for each change, and the repository's own
`AGENTS.md` is what makes every session follow it.

`[ours]` marks this plugin's own method; what is not marked is the cited source's published
statement, rewritten rather than quoted. A published page changes without notice: a reference
is a dated reading, not a guarantee.

Evidence quality, review convergence, design review and debt ratchets are not repeated here.
They belong to `agent-toolkit`: `verifying-a-claim`, `closing-a-review-loop`,
`design-patterns` with the `design-reviewer` subagent, and `measuring-technical-debt`. The
skills here link to them by name.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
