# Spec Kit: what it prescribes

GitHub's Spec Kit is a toolkit for spec-driven development: a `specify` CLI that sets up a
project, plus agent commands that walk a feature from principles to code. Rewritten from its
public repository and documentation; not an install guide.

## The idea

- The specification is the primary artifact and code is its expression. Maintaining software
  means evolving the spec; a defect is fixed in the spec and plan that produced it as well as in
  the code.
- A **constitution** (`.specify/memory/constitution.md`) holds the project's principles. The plan template
  carries gates that check the plan against it; an exception must be written down and justified
  rather than passed silently. The published example constitution includes test-first (tests
  written and failing before implementation), simplicity and anti-abstraction articles; a project
  writes its own.
- Ambiguity is flagged, not guessed: the spec template asks for
  `[NEEDS CLARIFICATION: <question>]` markers, and the spec is not complete while any remain.

## The commands and what each leaves behind

Command names below follow the documentation's hyphenated form; some agents spell them with a
dot (`/speckit.specify`).

| Order | Command | Produces |
|---|---|---|
| once | `/speckit-constitution` | the constitution |
| 1 | `/speckit-specify` | a numbered feature branch and `specs/<branch>/spec.md` — user stories, acceptance criteria, measurable success criteria; what and why, not how. Also maintains `checklists/requirements.md`. |
| 2 (optional) | `/speckit-clarify` | asks targeted questions about underspecified parts and writes answers back into the spec |
| 3 | `/speckit-plan` | `plan.md` with technical choices, plus `research.md`, `data-model.md`, `contracts/`, `quickstart.md` |
| 4 (optional) | `/speckit-checklist` | a custom checklist under `checklists/` that tests the *requirements* ("unit tests for requirements"); a checked item means the requirement meets the criterion, not that code is done |
| 5 | `/speckit-tasks` | `tasks.md`, dependency-ordered; tasks that may run in parallel are marked `[P]` |
| 6 (optional) | `/speckit-analyze` | read-only consistency report across spec, plan and tasks; fix at the source and rerun |
| 7 | `/speckit-implement` | code, following `tasks.md`; asks before continuing if checklist items are unchecked |
| 8 | `/speckit-converge` | compares code with spec, plan and tasks; appends tasks for gaps. Repeat implement and converge until it reports converged. |

Short path: specify → plan → tasks → implement → converge. Full path adds constitution,
clarify, checklist and analyze.

Implementation order in the methodology: contracts first, then tests (contract, integration,
end-to-end, unit), then the code that makes them pass.

## Extensions worth knowing about

- A **bug** extension (`/speckit-bug-assess`, `-fix`, `-test`) keeps reports under
  `.specify/bugs/<slug>/` and ends in a verdict of `verified`, `partial` or `failed`; only
  `verified` confirms the fix.
- An **assessment** extension (`/speckit-assess-intake`, `-research`, `-define`, `-shape`,
  `-decide`) ends in `go`, `needs-clarification` or `kill`; a `go` hands a summary to
  `/speckit-specify`.

## Sources (read on 2026-12-06)

- <https://github.com/github/spec-kit>
- <https://github.com/github/spec-kit/blob/main/spec-driven.md>
- <https://github.github.io/spec-kit/quickstart.html>
- <https://github.com/github/spec-kit/blob/main/templates/commands/constitution.md> (the
  constitution's path, read on 2026-12-13)
