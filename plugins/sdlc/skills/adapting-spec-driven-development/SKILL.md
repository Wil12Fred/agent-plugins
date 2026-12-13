---
name: adapting-spec-driven-development
description: >
  Use when a change should be specified before it is built, without installing Spec Kit or
  OpenSpec: which artifacts a bug, a feature or an epic deserves, where they live, checking
  the plan against the repository's principles (its constitution), taking acceptance criteria
  from the ticket, tracing each to a test and evidence, and what happens to a finished spec.
  Also explains what both tools prescribe. Do not use to write the convention into a
  repository (`setting-up-sdd`), to turn a raw ticket into a plan (`intaking-a-ticket`), or to
  judge whether evidence proves a criterion (`agent-toolkit:verifying-a-claim`).
---

# Adapting spec-driven development to a ticket-driven repository

What the two tools prescribe, rewritten from their public pages:
[`references/spec-kit.md`](references/spec-kit.md) and
[`references/openspec.md`](references/openspec.md). Everything below is **[ours]**: the
mapping onto tickets.

## The ticket is the change

Both tools centre on a unit of change — a Spec Kit feature directory, an OpenSpec change
folder. In a ticket-driven repository **that unit already exists: the ticket**. So:

- one ticket → one change folder, named after the ticket key: `specs/PROJ-123-short-name/`
  (or `openspec/changes/PROJ-123-short-name/` if the repository already uses that layout);
- the ticket stays the system of record for status and conversation; the folder holds what the
  code must satisfy, versioned with the code;
- if the repository already has a convention (an ADR folder, `docs/specs/`), use it. A second
  convention next to the first is debt.

Do not install either tool to get this; their templates are Markdown and the structure is the
value. Install one only if the team decides to adopt it, and then follow its docs, not this.

**No tickets?** One folder per topic, `specs/<topic>/`, and the spec says who asked and when.
The rest applies as written.

If the repository has no written convention, `setting-up-sdd` leaves one, with templates for
the files named below.

## The principles come before the plan

The **constitution** is the set of rules every change respects. It outlives any spec.

- Find its one home: `.specify/memory/constitution.md` when it exists, else the rules in
  `AGENTS.md`. Open it: only `AGENTS.md` reaches a session by itself.
- The spec lists the rules the change touches. A plan that breaks one either changes, or
  writes down the exception and its reason **before** the code, for whoever approves the spec.
- A rule that is wrong is changed in its own change, not bent in a spec.

## Size the artifacts by ticket type

| Ticket | Artifacts | Why |
|---|---|---|
| **Bug** | none beyond the ticket, or one `spec.md` holding: observed vs expected, the reproduction, the acceptance criterion, the regression test that fails before the fix | The spec of a bug is its reproduction. A plan and task list for a one-line fix is ceremony. |
| **Feature** (one repository, one reviewer) | `spec.md` (what and why, criteria, scenarios), `plan.md` (approach, files touched, data changes), `tasks.md` | Spec Kit's specify → plan → tasks; OpenSpec's proposal → specs → tasks. `design.md`/research only if a real choice was made. |
| **Epic** (several tickets or repositories) | a `proposal.md` at the epic (why, scope in and out, the child tickets, the deploy order across repositories), then each child is a feature or bug above | OpenSpec's proposal is the right shape for scope; each child keeps its own small spec. |

Trap: writing the epic's whole design into one spec. It goes stale the day the first child
merges. Keep the epic to scope and order; the detail lives with each child.

## Acceptance criteria come from the ticket

- **Copy** the ticket's acceptance criteria into the spec verbatim, numbered `AC-1`, `AC-2`…
  and link the ticket.
- If the ticket has none, write **"Acceptance criteria: none in the ticket"** and list the
  questions that would produce them. Do not invent criteria and present them as the ticket's:
  an invented criterion gets approved as if the product owner had asked for it.
- Proposed criteria are allowed, **marked as proposed** and sent back to the ticket for
  confirmation. Spec Kit's `[NEEDS CLARIFICATION: …]` marker is the right habit: flag it,
  do not guess it.
- Scenarios in WHEN/THEN form (OpenSpec) are a good way to make a criterion testable. They
  refine a criterion; they do not add new ones silently.

## Traceability: criterion → test → evidence

One table in the spec, filled as the work proceeds:

| Criterion | Test | Evidence |
|---|---|---|
| AC-1 refund over the original amount is refused | `test_refund_over_amount_refused` | CI job for commit `abc1234`, passing; test shown failing on the base first |
| AC-2 … | none (manual) | screenshot / log line with request id, in the merge request |

- Every criterion has a row. "None" is an allowed value in the Test column, never a blank.
- Evidence names the commit it was measured on. A green run on another commit is not
  evidence for this one; see `agent-toolkit:verifying-a-claim` for the rest.
- A reviewer reads this table first (`reviewing-a-merge-request`).

## When the code is done

OpenSpec archives a change by merging its delta into the living spec; Spec Kit keeps a spec
per feature. In a ticket repository, decide once which you are doing:

- **living specs** — after merge, fold the behaviour into the domain's spec and delete or
  archive the change folder; good when the team reads specs to understand the system;
- **per-ticket record** — leave the folder as a dated record; cheap, but nobody should read it as
  current behaviour.

Not deciding produces both, and two descriptions of one behaviour that disagree.

**Without a living spec, the README is it.** What is still useful (decisions, limits, what is not
done) moves to the package's README, or to `docs/` when it is long, in the change that lands the
work, and the spec is deleted: git keeps it. Keep a contract others build against, a spec that
code still cites, and a postponed proposal that says so. Where a ticket's folder is cited by
path from elsewhere, choose the per-ticket record instead.
