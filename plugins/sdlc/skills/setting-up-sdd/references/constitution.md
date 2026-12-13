# The constitution: what it is and where it lives

## What Spec Kit prescribes

- The constitution holds the project's principles, at `.specify/memory/constitution.md`.
- The plan template has gates that check the plan against it; an exception is written down and
  justified.
- The pages read do not say in so many words that it must be committed. They assume it: the
  command's template suggests a commit message for amending it, and the upgrade guide restores it
  with `git restore`.

OpenSpec's README describes no equivalent.

## How to place it [ours]

| The repository | Home | Read |
|---|---|---|
| has few rules | a section of `AGENTS.md` | in every session |
| has many, or uses Spec Kit | `.specify/memory/constitution.md` | at the gates `AGENTS.md` names: before the plan, before the review |

- **One home.** A rule written in both will disagree with itself. What to build and how well goes
  in the constitution; how to operate the repository goes in `AGENTS.md`.
- **Versioned.** A leading dot hides a folder from a listing, not from git.
- **Short.** Read whole at every gate, it costs its whole length each time. Keep principles in it
  and link procedures, one file per moment.
- **Each rule carries its exceptions**, and says whether something checks it or a person does.

## Sources (read on 2026-12-13)

- <https://github.com/github/spec-kit>
- <https://github.com/github/spec-kit/blob/main/templates/commands/constitution.md>
- <https://github.com/github/spec-kit/blob/main/docs/upgrade.md>
- <https://github.com/Fission-AI/OpenSpec>
