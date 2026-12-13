---
name: sdd-implement
description: >
  Use to build an approved spec: goes through `tasks.md` in order, sees each test fail before writing
  the code that passes it, ticks only what was checked, and stops when reality contradicts the plan.
  For a small bug it works from the spec alone. Do not use for work that has no spec, to write the
  plan or the tasks (`sdd-plan`, `sdd-tasks`), or to close the change (`sdd-archive`).
---

# Implementing an approved change

**Which change.** The folder named in the request; else the one whose ticket or name matches the
branch; else the only one not done under `specs/`. Two candidates: ask. Say which one is used.

## 1. Before touching code

- `Status: approved` or `in progress`. If it is a proposal, ask for approval and stop. Asking to
  implement this spec by name is approval: record it.
- Read the spec, plan, tasks and rules again from disk: they may have been edited.
- Pending questions that affect a task, or unticked `checklists/`: say so and ask whether to go on.
- The branch is not the main one, and the tree has no changes of someone else's. Never discard them.
- Run the existing tests and note what already fails.

Set `Status: in progress`.

## 2. Task by task

In order. For each one:

1. The test first, and **see it fail for the expected reason**. One that passes before the code exists
   proves nothing.
2. The smallest code that passes it, in the style of the files around it.
3. Run the task's check. Tick `[x]` **only if it passed**, right then and not all at the end.

Tasks marked `[P]` may run in parallel if they touch different files. A bug without `tasks.md`:
reproduce it, the regression test that fails, the fix, the test that passes.

Nothing outside the tasks. An improvement seen on the way is noted, not made.

## 3. When reality contradicts the plan

Stop that task and say what was found. A detail is corrected in `plan.md` or `tasks.md` and noted. If it
changes the scope, a criterion or a rule, **the spec changes first and is approved again**. Never adapt a
criterion, or weaken a test, so that the code passes.

A task that cannot be undone or that leaves the repository (a migration, a deploy, a message) needs
the user's yes at that moment, even if the spec is approved.

## 4. At the end

- The whole suite and the repository's own checks, with their result as it was.
- The evidence table of the spec: criterion, test, result and commit. What was not verified says so.
- Report what was done, what was not and why, and the changes to the plan. Next: `sdd-analyze`, the
  repository's review, then `sdd-archive`.

Committing and pushing follow the repository's rules; with none, the user decides.

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
