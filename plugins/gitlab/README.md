# gitlab

2 skills about the GitLab REST API and the `glab` CLI, written from GitLab's public
documentation only. Each `SKILL.md` holds the decisions and traps; `references/` holds the
facts, every page ending in its sources and the day they were read.

| Skill | Answers |
|---|---|
| `gitlab-api-and-auth` | which token type and scope, where the token goes (REST header vs git Basic auth), encoded project paths, status codes, leaked-token revocation and push protection, `glab` against a self-managed host |
| `gitlab-merge-request-api` | reading a merge request (diffs, discussions, approvals, pipelines), posting a note or a diff note, approving, and the `glab mr` equivalents |

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). Hosts in examples are placeholders
(`gitlab.example.com`, `group/project`). A vendor changes its pages without notice: a
reference is a dated reading, not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
