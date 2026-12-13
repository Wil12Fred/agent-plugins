---
name: intaking-a-ticket
description: >
  Use when a raw ticket arrives and must become a placed, estimated one before anyone
  writes code: snapshotting what the ticket says, reproducing the problem or locating the
  code, reading data read-only, listing gaps and questions, estimating, and deciding whether
  to split a ticket that exceeds its time box or to escalate it. Works with any tracker. Do
  not use once implementation has started, to write the spec or the technical plan of the
  change (`sdd-specify`, `sdd-plan`), for an incident (`reconstructing-an-incident`), or for a
  tracker's API.
---

# Intaking a ticket

Everything here is **[ours]** unless it links a reference.

**Intake writes no product code.** Not a quick fix, not a branch with "just the obvious part".
Code written before the change is agreed becomes the plan, and it is reviewed as if it had been.
Throwaway scripts to reproduce or to read data are fine; they are not committed to the product.

## 1. Snapshot the ticket

Copy, into your working notes, what the ticket says **now**: title, description, acceptance
criteria, attachments, the last comments, links, reporter, date. Tickets get edited; the estimate
must say which version it answered. Note what is **not** there (no criteria, no steps to
reproduce, no environment).

## 2. Reproduce or locate

- **Bug:** reproduce it, in the lowest environment where it occurs, with the exact input. A
  bug you cannot reproduce is a question to the reporter, not a fix to guess.
- **Feature or change:** locate the code it will touch — entry point, the call chain, the
  data it reads and writes, the tests around it. List the files.
- Write down **what touched it last** (recent commits and deploys in that area); it is the
  cheapest lead there is.

## 3. Read data, read-only

When the ticket depends on production-like data: read-only credentials or a replica, a
`SELECT` with a `LIMIT`, never an `UPDATE` "to check". Record each query and the time you ran
it; a count without its query cannot be checked by anyone else. Keep personal data out of the
ticket; quote ids, not people.

## 4. Gaps and questions

List what you do not know, each as a question with who can answer it:

- missing acceptance criteria (write "none in the ticket", do not invent them;
  see `sdd-specify`);
- ambiguous behaviour: flag it as needing clarification rather than choosing silently;
- dependencies on other teams, repositories or releases.

## 5. Estimate

Estimate against what step 2 located, not against the title: which code and data move, which
tests are missing, how many repositories, whether something cannot be undone. Give a range and the
assumption that would break it.

**The technical plan is not written here.** Choosing the approach belongs to `sdd-plan`, once the
spec is approved: two plans for one ticket end up disagreeing. If the size depends on which
approach is taken, say so and give a range for each.

## 6. Split or escalate

**Split** when the estimate exceeds the team's time box for one ticket, or the change would be too
large to review in one sitting. Split into pieces that each ship and keep the build green:
vertical slices, a preparatory refactor first, shared stubs first. The published splitting
strategies: [`references/splitting-and-clarifying.md`](references/splitting-and-clarifying.md).

**Escalate** — to whoever owns priority, not around them — when:

- the ticket is really a production incident (users affected now): stop intake, go to
  `reconstructing-an-incident` and the team's incident process;
- the fix needs a decision you cannot make (product behaviour, cost, data deletion, a contract
  with a third party);
- reproducing or reading data needs access you do not have; ask for it, do not borrow it;
- the questions have been open longer than the time box and the estimate depends on them.

## The output

One comment on the ticket: the snapshot date, reproduction or location, data read (queries),
questions with owners, the estimate with its assumption, and split or escalation if
any. Status stays where the team's workflow puts an unstarted, estimated ticket.

Next: `sdd-specify`, which starts from this comment instead of asking again; `sdd-explore` first if it
is not clear that the change is worth making.
