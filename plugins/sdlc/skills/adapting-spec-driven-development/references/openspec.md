# OpenSpec: what it prescribes

OpenSpec adds a lightweight spec layer so that people and coding agents agree on what to build
before code is written. Rewritten from its public repository and docs; not an install guide.

## Positioning

- Iterative rather than phase-gated; built for existing codebases as well as new ones.
- Its own comparison calls Spec Kit thorough but heavyweight (rigid phase gates, more Markdown,
  a Python setup) and positions itself as the lighter option.

## Specs and changes

- **Specs** — `openspec/specs/<domain>/spec.md` — describe how the system behaves **now**. They
  are the source of truth.
- **Changes** — `openspec/changes/<name>/` — are proposed modifications, one folder each, so
  several can proceed in parallel. A change holds:
  - `proposal.md`: intent, scope in and out, high-level approach;
  - `specs/`: **delta specs** for the domains it touches;
  - `design.md`: technical approach, decisions, data flow, files changed; may be skipped when
    not needed;
  - `tasks.md`: a numbered checklist of small steps, each with how it will be verified.
- Artifact dependencies: proposal first; specs and design each need the proposal; tasks need
  specs and design. The docs call dependencies enablers, not gates.

## The delta format

- Sections: `## ADDED Requirements`, `## MODIFIED Requirements` (replaces the existing
  requirement), `## REMOVED Requirements`, and `## Purpose` to seed a new capability's spec.
- Each requirement: `### Requirement: <name>`, with normative wording by RFC 2119 keywords
  (SHALL/MUST, SHOULD, MAY).
- Each scenario: `#### Scenario: <name>` with GIVEN / WHEN / THEN (and AND) steps; testable;
  happy path and edge cases.
- Specs describe observable behaviour, not implementation.

## The workflow

| Step | Command (default profile) | Effect |
|---|---|---|
| optional | `/openspec-explore` | think the problem through before proposing |
| 1 | `/openspec-propose <name>` | creates the change folder with its artifacts |
| 2 | `/openspec-apply-change` | implements the tasks |
| 3 | `/openspec-archive-change` | merges each delta into the matching spec under `openspec/specs/`, then moves the change folder to `openspec/changes/archive/<date>-<name>/` |

Users of the older `/opsx:*` command names are pointed to an upgrade guide. Agents that take
`$` commands (Codex) spell them `$openspec-propose` and so on.

## Sources (read on 2026-12-06)

- <https://github.com/Fission-AI/OpenSpec>
- <https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md>
