---
name: sdd-tasks
description: >
  Use when a plan exists and must become an ordered list of small steps another person or agent
  could carry out: writes `tasks.md`, each task with its file, its criterion and how it is checked,
  tests before the code they cover. Do not use without a plan (`sdd-plan`), for a small bug
  (`sdd-implement`), or to create tickets in a tracker.
---

# Splitting the plan into tasks

**Which change.** The folder named in the request; else the one whose ticket or name matches the
branch; else the only one not done under `specs/`. Two candidates: ask. Say which one is used.

Read `spec.md`, `plan.md` and the rules. If the plan leaves something undecided, go back to `sdd-plan`:
a task never hides a decision.

## Each task

```
- [ ] T003 [P] <action> in `<path>` (AC-2). Check: <command or observation>
```

- `T001`, `T002`... in the order they are done. Numbers are not reused.
- `[P]` only when it can run at the same time as the previous one: other files, and nothing it needs is
  pending.
- The path is real. The criterion is the one it serves; none, if it prepares the ground.
- **Check** says how it is known to be done. "Review that it works" is not a check.
- Small enough to finish and verify in one sitting. No "and" joining two different things.
- It does not copy the plan: it cites the section, the table or the field.

## The order

1. What everything else needs.
2. One group per criterion, or a few together, that can be shown working on its own. Inside it: the
   test, **seen failing**, then the code that makes it pass.
3. What goes at the end: documentation, removing what is no longer used, deploy steps and how to check
   them. Closing the spec is not a task: `sdd-archive` does it after they are all ticked.

Something that cannot be undone (a migration, a deletion, a message to customers) is a task of its
own and says who authorises it.

## Check before handing over

Every criterion has at least one task and one test. Every task serves a criterion, a rule or the ground
work. Nothing needs something that comes later.

Write `tasks.md` from the template below. Report how many, which can run in
parallel, and the first group that can be shown. Next: `sdd-analyze`, then `sdd-implement`.

## Template: `tasks.md`

````markdown
# Tasks: <title>

Spec: [spec.md](spec.md). Plan: [plan.md](plan.md)

## Ground work

- [ ] T001 <action> in `<path>`. Check: <command or observation>

## AC-1: <what can be shown working>

- [ ] T002 Test for <behaviour> in `<path>` (AC-1). Check: it fails for the expected reason
- [ ] T003 <action> in `<path>` (AC-1). Check: T002 passes

## Closing

- [ ] T004 <documentation, removals, deploy>. Check: <command or observation>
````

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
