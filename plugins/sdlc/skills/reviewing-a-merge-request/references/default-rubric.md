# The default rubric: what to look at, and in which order

Further reading (not a step), through any `books` server: book `software-engineering`, sections
`7.1` (why review code) and `7.2.2` (what a reviewer looks for).

Applies only when the repository declares no review flow of its own. Unmarked lines restate
Google's published engineering practices for code review; **[ours]** lines are this plugin's
additions.

## The bar

- The purpose of review is that the overall health of the code improves over time, while
  authors keep making progress. Approve once the change clearly improves code health, even if
  it is not perfect; a change that clearly worsens it should not go in except in an emergency.
- Technical facts and data outrank opinion. The style guide is the authority on style; what it
  does not cover is preference, and the existing style of the file wins. When the author shows
  that several designs are equally valid, the author's choice stands.
- [ours] "The style guide" means the repository's own one. When the repository has a law
  (AGENTS.md, CONTRIBUTING, CI gates), that law is the guide.

## Reading order

1. **Broad view.** Read the description; decide whether the change should happen at all. If
   not, say so promptly, with the reason and what to do instead.
2. **The main parts.** Review the files with the largest logical change first. Send major
   design problems at once, before reading the rest, because later work may already be built
   on the change.
3. **The rest, in sequence,** skipping none. Reading the tests first helps to see what the change
   intends.

## What to look for

| Aspect | Question |
|---|---|
| Design | Do the parts fit together, does the change belong here, is now the time for it? |
| Functionality | Does it do what the author intended, and is that good for users and later developers? Edge cases, concurrency, bugs visible by reading. |
| Concurrency | Races and deadlocks deserve deliberate thought; running the code rarely shows them. |
| Complexity | At every level: can a reader understand it quickly? Is there generality nobody needs yet? |
| Tests | Present, normally in the same change; would they fail if the code broke; are they simple and maintainable? |
| Naming | Does the name say what the thing is or does, without being unwieldy? |
| Comments | Do they say *why*, not *what*? Are old TODOs and warnings now obsolete? |
| Style and consistency | Style guide first; otherwise match the surrounding code. Personal style is not a reason to block. |
| Documentation | If build, test, use or release changes, are the docs changed too? |
| Every line | Read all human-written code you were assigned; say so if you reviewed only part. |
| Context | Look at the whole file and the system, not just the hunk. Small losses of code health accumulate. |
| Good things | Say what was done well. |

## [ours] Additions for a ticket-driven repository

- **The ticket's acceptance criteria.** Each one maps to a test or to stated evidence. A
  criterion with neither is a question in the note, not an assumption.
- **The repository's gates, run.** Run the commands the CI runs, or read the pipeline result for
  this exact commit. A green badge on another commit proves nothing about this one.
- **Data and migrations.** Forward-only? Reversible? Safe on the table's real size? Backfill
  separate from schema change?
- **Configuration.** A new variable exists in every environment it is read in, and an unset one
  refuses rather than defaulting.
- **Observability.** A new failure path logs enough to find it by id later.

## Sources (read on 2026-12-06)

- <https://google.github.io/eng-practices/review/reviewer/standard.html>
- <https://google.github.io/eng-practices/review/reviewer/navigate.html>
- <https://google.github.io/eng-practices/review/reviewer/looking-for.html>
