---
name: sdd-analyze
description: >
  Use to check that a change holds together, without editing anything. Before coding: spec, plan
  and tasks against each other and against the repository's rules. After coding: the code against
  the spec, listing what is missing, different or extra. Do not use to grade the wording of
  requirements (`sdd-checklist`), to fix what it finds, or to review a merge request
  (`reviewing-a-merge-request`).
---

# Analyzing a change

**Read only.** It edits no file, not even to fix a typo. Commands that only read or run tests are fine.

**Which change.** The folder named in the request; else the one whose ticket or name matches the
branch; else the only one not done under `specs/`. Two candidates: ask. Say which one is used.

## Before the code: do the documents agree?

Read `spec.md`, `plan.md`, `tasks.md` and the rules. Look for:

- **Rules:** something that breaks one with no approved exception. Always critical; the rule is not
  reinterpreted to make it fit.
- **Coverage:** a criterion with no task or no test; a task that serves nothing.
- **Contradictions:** limits, names, states or fields that differ between documents; an order that
  cannot work.
- **Vague or unfinished:** "fast", "TODO", a pending question, a criterion that could not fail.
- **Reality:** paths, tables or functions the plan takes for granted and the code does not have.

## After the code: does it do what was agreed?

When there is code for the change (its branch, ticked tasks), also compare that code. The spec is the
reference; the ticks in `tasks.md` are claims to be checked.

| Finding | Meaning |
|---|---|
| Missing | a criterion or a decision with no code |
| Partial | the happy path only; a failure case of the spec not handled |
| Different | the code does something else. Say which of the two looks wrong; do not assume it is the code |
| Extra | behaviour nobody asked for |
| Unproven | code with no test, or a test that would pass without it |

Run the tests that exist and say on which commit. What could not be run is *not verified*, never *correct*.

## The report

| Id | Severity | Where | What | Suggested fix |
|---|---|---|---|---|

- **Critical:** breaks a rule, or a criterion nobody covers. **High:** contradiction, or a criterion that
  cannot be tested. **Medium:** a missing edge case, drifting names. **Low:** wording.
- `file:line` in each one. Fifty at most; count the rest.
- A criteria table: criterion, tasks, test, state.
- No findings is a valid result: say what was looked at.

End with the next step: the command that fixes each kind (`sdd-specify`, `sdd-plan`, `sdd-tasks`), or
that it is ready for `sdd-implement` or `sdd-archive`. Offer to write the fixes; do not start.

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
