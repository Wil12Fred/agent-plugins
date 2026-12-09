---
name: requesting-a-merge-request-review
description: >
  Use when a merge request is ready and someone must be asked to review it: choosing the
  reviewers by the project that owns the ticket rather than by the repository, asking them
  one at a time, falling back when the project has no second reviewer, asking again after
  a rework, and keeping related merge requests with one reviewer. Reads the team list from
  the one document the repository keeps it in. Do not use for doing the review
  (`reviewing-a-merge-request`), for deciding when reviewed work is finished
  (`agent-toolkit:closing-a-review-loop`), or for merging.
---

# Requesting a merge request review

Everything in this file is **[ours]** unless it links a reference; how the forges request
reviews and keep or drop approvals on a push is in
[`references/review-requests-and-stale-approvals.md`](references/review-requests-and-stale-approvals.md).
Names below ("member A", "member B") are placeholders;
the real people come from the repository's own team document.

## 0. Find the team document first

The list of who belongs to which project lives in **one** place in the repository that uses
this rule: its team or roles document (AGENTS.md or CLAUDE.md usually points to it). Read it
there every time.

**Never copy names into another file**: not a skill, a prompt, a constitution or a ticket
template. Point to the document instead. A name copied elsewhere is right on the day it is
written and silently wrong after the next team change. If the repository has no such
document, say so and ask who reviews; do not infer a team from commit history.

## 1. The ticket's project chooses the reviewers, not the repository

A merge request belongs to the project of the **ticket it was made for**. A merge request in
another service's repository, opened for a backend ticket, is a backend merge request and
goes to the backend project's members.

A ticket from another project that was opened **because it blocks** the first one (say, a
support ticket that blocks a backend ticket) belongs to that other project. Its merge
request goes to the members of that other project, even if the work serves the first.

Trap: choosing the people who usually touch the repository. They may not know the ticket's
context, and the owning project loses sight of a change it is accountable for.

## 2. One reviewer at a time

1. Ask **reviewer 1**: set them in the merge request's reviewer field **and** tell them
   directly (a direct message). The field alone is easy to miss. After a rework, use the
   forge's re-request rather than a new comment, so it lands in their review queue.
2. Ask **reviewer 2** only after reviewer 1 approves. Two people reviewing the same head at
   once duplicate comments and race on the rework.

## 3. When the project has no second reviewer

If the owning project has only one member, or the second is not available, ask someone
outside it: usually the person who answers quickly and well. Say in the request why they
were chosen, so the owning project knows its own review is incomplete.

## 4. A rework resets the review

A reviewer who appears on a merge request from **before a rework** did not review the new
head. Ask a member of the owning project again.

Some repositories do **not reset approvals on push** (a GitLab project can keep approvals;
on GitHub dismissing stale approvals is opt-in). There an old approval still shows on
the new head, and it does not count: check which commit each approval was given on before
treating the merge request as approved.

## 5. Related merge requests go to the same reviewer

Merge requests that make one change across repositories, or that depend on each other, go to
the same reviewer. Split reviewers each see half a change, and the deploy order
(`reviewing-a-merge-request` § 5) falls between them.

## Example (placeholders)

A backend ticket needs one change in the backend repository and one in a web repository.
The team document lists member A and member B under backend.

- Both merge requests are backend: they go to member A first, field and direct message (§1,
  §2, §5).
- Member A approves; then member B is asked (§2).
- Member B is on leave: the request goes to the person who usually answers fast, saying why
  (§3).
- A rework follows member A's comments: member A's old approval does not cover the new head,
  so member A is asked again (§4).
