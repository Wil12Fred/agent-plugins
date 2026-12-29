# Splitting work and flagging what is unclear

Further reading (not a step), through any `books` server: book `software-engineering`, sections
`4.3` (splitting stories) and `7.3.1` (small changes).

Unmarked lines restate the cited sources; **[ours]** lines are this plugin's application to
ticket intake.

## Why small changes

A small change is one self-contained change that does one thing, with its tests and enough
context to review it. There is no fixed size: around 100 lines is usually reasonable and 1,000
usually too large, and the number of files counts too. Small changes are reviewed faster and
more thoroughly, introduce fewer bugs, waste less when rejected, merge and roll back more
easily.

- [ours] A ticket that cannot become small changes is a ticket that should be split before it
  is estimated: an estimate of a change nobody can review is not an estimate.

## Ways to split

| Strategy | What it means |
|---|---|
| Stacking | Send one small change for review and build the next on top of it. |
| By files | Separate parts that need different reviewers (an interface definition and its user, a code change and the config that turns it on). |
| Horizontal | Build shared code or stubs first so the layers can proceed independently. |
| Vertical | Cut into smaller full-stack features that can proceed in parallel. |
| Grid | Combine both: each cell of layer × feature is its own change. |

- Refactoring goes in its own change, apart from a feature or a fix; a trivial rename may stay.
- Tests go in the same change as the logic they test; independent test work may go first.
- Each change must leave the system working on its own.
- Deleting whole files, or a change produced by a trusted automatic refactoring tool, can be
  large; if a change truly cannot be split, agree it with reviewers in advance.
- [ours] Each split piece becomes its own ticket, linked to the original, with its own
  acceptance criteria taken from the original's.

## Flag, do not guess

Spec Kit's spec template asks the author to mark every ambiguity as
`[NEEDS CLARIFICATION: <the specific question>]` rather than guessing, and does not treat the
spec as complete while any marker remains; its `clarify` step asks targeted questions and
writes the answers back.

- [ours] At intake the same habit applies to the ticket: every guess becomes a question in the
  intake comment, with the person who can answer it.

## Sources (read on 2026-12-06)

- <https://google.github.io/eng-practices/review/developer/small-cls.html>
- <https://github.com/github/spec-kit/blob/main/spec-driven.md>
- <https://github.github.io/spec-kit/quickstart.html>
