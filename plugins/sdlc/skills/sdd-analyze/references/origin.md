# Where `sdd-analyze` comes from

Rewritten from both projects' public repositories (MIT), not copied.

| From | What |
|---|---|
| Spec Kit `analyze` | read-only comparison of spec, plan and tasks; the constitution cannot be negotiated here; severities; coverage table; at most fifty findings |
| Spec Kit `converge` | comparing the code with what was agreed |
| OpenSpec `verify-change` | the same comparison by completeness and correctness |
| [ours] | one command for both moments; it does not add tasks by itself, as `converge` does; checking that paths named in the plan exist; *unproven* as a finding |

## Sources (read on 2026-12-13)

- <https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md>
- <https://github.com/github/spec-kit/blob/main/templates/commands/converge.md>
- <https://github.com/Fission-AI/OpenSpec/blob/main/skills/openspec-verify-change/SKILL.md>
