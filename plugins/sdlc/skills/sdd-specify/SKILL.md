---
name: sdd-specify
description: >
  Use to write the spec of a change before any code: what changes and why, what is out of scope,
  which rules of the repository it touches, and acceptance criteria that can be tested. Creates
  the change's folder and `spec.md`, sized to a bug, a feature or an epic. Do not use to decide
  whether an idea is worth it (`sdd-explore`), for the technical solution (`sdd-plan`), or to
  change the rules (`sdd-constitution`).
---

# Writing the spec

**What and why, never how.** No framework, table or class: that is `sdd-plan`.

## 1. Understand

- Read the request or the ticket whole, the constitution (or the rules in `AGENTS.md`), and the
  code and docs the change touches. Tell what the system does today from what is assumed.
- If something would change scope, visible behaviour, compatibility or a criterion, and nothing
  decides it: **ask before creating anything**. Minor gaps get a stated assumption.
- One change per spec. Two that could ship apart are two.

## 2. Create the folder

`specs/<TICKET>-<short-name>/` with a ticket, else `specs/<short-name>/`: two to four words, such as
`fix-payment-timeout`. Follow the repository's own layout when it has one. If it exists, update it;
never overwrite. Do not create a branch unless asked.

## 3. Size it

| Change | What to write |
|---|---|
| **Bug** | `spec.md` with observed against expected, the reproduction and one criterion. No plan, no tasks |
| **Feature** | the whole template, then `sdd-plan` and `sdd-tasks` |
| **Epic** | only why, scope, the child changes and their order. Each child has its own spec: detail written here is stale when the first one lands |

## 4. Write `spec.md`

From the template below, in the language of the repository's documents. Drop a
section that does not apply.

- **Behaviour** goes under Added, Modified (before and after) or Removed. `sdd-archive` later takes
  it to the living documentation from there.
- **Criteria** given by whoever asked are copied as they were, numbered `AC-1`, `AC-2`. Yours are
  marked `(proposed)`. If none were given, say so. Each is WHEN / THEN, or a measurable result:
  "fast" is not one, "under 2 seconds with 1,000 orders" is. Include the failure cases.
- **Rules it touches:** respected, or the exception and its reason. A request that breaks a rule is
  said to the user at once, not only in the file. If nobody answers, write the spec respecting the
  rule, with the request copied as it came and the conflict as an open question.
- **Open questions** as `[NEEDS CLARIFICATION: question, who can answer]`. At most three, the ones
  with most impact: scope, then security and privacy, then experience.

## 5. Check it, then stop

Read it as a tester: could each criterion fail? Is anything in it a *how*? Is the scope bounded?
Fix what fails. Leave `Status: proposal`: **only the user approves**.

Report the path, the conflicts with rules, the assumptions and the questions. Next: `sdd-clarify` if
questions remain, else approval and `sdd-plan` (a bug goes to `sdd-implement`).

## Template: `spec.md`

````markdown
# <Title>

Status: proposal <!-- proposal | approved | in progress | done | postponed -->
Source: <ticket link, or who asked and when>

## Why

<The problem, who has it, and what it costs today.>

## Scope

- In: <what this delivers>
- Out: <what it does not>

## Behaviour

### Added

- <what the system will do that it does not do today>

### Modified

- <behaviour>. Before: <today>. After: <then>.

### Removed

- <what stops, and what replaces it>

## Acceptance criteria

- **AC-1** WHEN <event> THEN <observable result>
- **AC-2** (proposed) WHEN <failure> THEN <observable result>

## Rules it touches

| Rule | Respected, or exception and why |
|---|---|
| <rule> | respected |

## Assumptions and open questions

- Assumption: <what was taken as true, and why>
- [NEEDS CLARIFICATION: <question>, <who can answer>]

## Evidence

| Criterion | Test | Evidence, with its commit |
|---|---|---|
| AC-1 | none yet | none yet |
````

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
