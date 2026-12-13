---
name: sdd-plan
description: >
  Use when a spec is approved and needs its technical solution: checks it against the repository's
  rules, resolves unknowns by reading or measuring, chooses an approach with the alternative it
  rejects, and writes what changes, the risks and how to go back, in `plan.md`. Writes no product
  code. Do not use for a small bug (`sdd-implement`), to split the work (`sdd-tasks`), or for a
  plan that has no spec.
---

# Planning the solution

**Which change.** The folder named in the request; else the one whose ticket or name matches the
branch; else the only one not done under `specs/`. Two candidates: ask. Say which one is used.

## 1. Gate

- `Status: approved`, or the user approves now: record it. A plan on an unapproved spec is guesswork.
- No `[NEEDS CLARIFICATION]` that affects the design: otherwise `sdd-clarify`.
- The rules: list those the solution touches. Breaking one means another solution, or an exception
  written in the spec with its reason and approved. Check again when the plan is finished.

## 2. Resolve what is not known

Read the code that will change, its tests and its callers, and how the repository already solves
something similar. A doubt about a library, a limit or a volume is settled with its documentation or
a measurement, not from memory. Record decision, reason and rejected alternative.

## 3. Write `plan.md`

From the template below:

- the approach in a few sentences, and the alternative rejected with its reason;
- what changes, by real path. Data and contracts between systems are stated exactly: fields, types,
  limits, errors, and what happens to existing data and older callers;
- how each criterion will be proven;
- risks, how each would be noticed, and how to undo it. Say it plainly when something cannot be undone.

Put in a file of its own (`data-model.md`, `contracts/`) only what is long or what others will build
against. **Do not repeat the spec:** cite `AC-n`. No code beyond a signature or a query that decides
something.

Simplest solution that meets the criteria. Each new dependency, service or abstraction says which
criterion needs it.

## 4. Stop

Report the approach, exceptions to rules, what cannot be undone and what was measured against what was
assumed. Next: `sdd-tasks`, or `sdd-checklist` first in a risky area.

## Template: `plan.md`

````markdown
# Plan: <title>

Spec: [spec.md](spec.md)

## Approach

<The solution in a few sentences.>

## Decisions

| Decision | Why | Rejected, and why |
|---|---|---|

## What changes

| Where | Change |
|---|---|
| <real path, table or contract> | <what> |

Existing data and older callers: <what happens to them>

## How each criterion is proven

| Criterion | Test or measurement |
|---|---|
| AC-1 | <which> |

## Risks and going back

| Risk | How it would be noticed | How to undo it |
|---|---|---|
````

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
