---
name: reviewing-a-merge-request
description: >
  Use when asked to review a merge request, pull request or branch and write the review
  note. Defers to the repository's own review flow if it declares one; otherwise derives
  the repository's law and applies a default rubric. Severity by the origin of each finding
  (introduced, made worse, untouched), edge cases of the inputs the diff touches, and a
  note with result, blockers, optional improvements and what is done well. Do not use for
  structure against a design profile (`agent-toolkit:design-reviewer`), review convergence
  (`agent-toolkit:closing-a-review-loop`), evidence quality
  (`agent-toolkit:verifying-a-claim`), or merging.
---

# Reviewing a merge request

Everything in this file is **[ours]** unless it links a reference; the references carry the
published practice it rests on.

## 1. Resolve whose rules apply

In this order, and stop at the first hit:

1. **The repository declares a review flow.** A skill or command that AGENTS.md or CLAUDE.md
   points to, a `CODE-REVIEW`/`REVIEWING` document, a review section in CONTRIBUTING, a
   checklist in the merge request template. That flow is **mandatory**; this skill only
   supplies what it leaves out (severity by origin, the note's shape) and never overrides it.
2. **No declared flow.** Derive the repository's **own law** and apply the default rubric
   ([`references/default-rubric.md`](references/default-rubric.md)) on top of it:
   - AGENTS.md / CLAUDE.md and the files they import;
   - a constitution, CONTRIBUTING, style guide or `.agent-rules`-like declaration;
   - the commands the repository runs (Makefile, task runner, package scripts);
   - **the real CI and coverage gates**, read from the pipeline definition, not from the
     README that describes them.

**A violation of the repository's own law is a blocker**, whatever the default rubric thinks of
it. Say which file and line states the rule. A rule you cannot point to is a preference: mark it
optional.

Trap: reviewing by your own taste because the repository's law was in a file nobody linked.
Search for it before writing the first comment.

## 2. Read the change before judging it

Read the ticket and the description first; decide whether the change should exist at all; then
the main files; then the rest, tests early. Running order and reasons:
[`references/default-rubric.md`](references/default-rubric.md).

**If the change has a spec** (`specs/<change>/spec.md`, or the repository's own layout), whether it does
what was agreed is `sdd-analyze`'s question. Start from its report if it was made on this commit;
otherwise run it. Take its *missing*, *different* and *unproven* findings into the note, with their
severity decided here by steps 1 and 3, and spend the review on what it does not look at: risk, the
repository's law, inputs, design. Do not compare the criteria a second time. An *extra* it finds is a
question to the author, not a fault by itself. With no spec, the ticket's criteria are checked here.

Get the base: `git merge-base <base> HEAD`, then `git diff <merge-base>...HEAD`. Judging the
diff against a moved base attributes other people's work to this change.

## 3. Severity by origin

For each finding, decide from the diff and the base branch which of three it is:

| Origin | How you know | Can it block? |
|---|---|---|
| **Introduced** | the lines are added or changed by this diff | yes, if it is operational risk |
| **Pre-existing, made worse** | the defect exists on the base, and this diff widens its reach (new caller, more traffic, removed guard) | yes, if it is operational risk |
| **Pre-existing, untouched** | exists on the base, diff neither touches nor reaches it | **never** |

**Operational risk** — the only thing that blocks besides the repository's own law:

- availability (outage, unbounded work, retry storm, lock or migration on a hot table);
- security and privacy (secret, injection, data exposed beyond its audience);
- auth and session isolation (one user reaching another's data or session);
- money correctness (amount, currency, rounding, double charge, lost refund);
- data integrity (lost, duplicated or silently rewritten records, irreversible migration);
- deploy safety (no rollback path, order-dependent release, config missing in an environment).

Everything else (naming, structure, a missing abstraction, a test that could be nicer) is an
optional improvement, however strongly you feel. Name the quality characteristic it touches if
that helps the author: `iso-quality-model`.

**Pre-existing and untouched:** record it (a ticket, `PROJ-123`-style key in the note) and say
in the note that it was found and is not this change's to fix. Blocking a change for the
debt it walked past teaches authors to stop walking past.

To prove an origin, check out the base and show the defect there. "I think it was already
like that" is not an origin; see `agent-toolkit:verifying-a-claim`.

## 4. Edge cases of the inputs the diff touches

For every input the change reads or newly passes on (request field, column, message
attribute, environment variable, function argument):

- **absent** (key missing), **null**, **wrong domain but valid type** (negative quantity,
  past expiry, unknown enum string, other tenant's id), **malformed** (bad encoding, wrong
  format, oversize);
- follow each value **through the call chain** to where it is stored, charged, sent or
  compared. The defect usually lives two calls away from the diff.

When the behaviour for a case cannot be inferred from the code, **ask for the test that
proves it**, not for a redesign. "What does `applyDiscount` do with a null `couponCode`? A test
for it settles this" is answerable; "rework the discount flow" is not.

## 5. Across repositories

A change that needs another repository's change first is not a blocker on this merge request.
Ask for the **deploy order to be written down** (in the description or the ticket): which
change ships first, what happens if only one is live, how to roll back each.

## 6. The note

Shape and comment labels: [`references/the-note.md`](references/the-note.md). In short —
**result**, **blockers** each with its production impact, **optional improvements**,
**what is done well**, and the pre-existing findings you recorded.

**Approving is not merging.** An approval states that the change meets the bar. Merging is the
author's or the maintainer's act, under the repository's rules; a reviewer, human or agent,
does not do it as part of a review.
