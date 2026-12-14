# jira

2 skills about the JIRA Cloud REST API, written from Atlassian's public documentation only.
Each `SKILL.md` holds the decisions and traps; `references/` holds the facts, every page
ending in its sources and the day they were read.

| Skill | Answers |
|---|---|
| `jira-adf-and-comments` | ADF node shapes, v3 (ADF) vs v2 (string) bodies, adding and editing a comment, mentions by `accountId`, attachments and showing one inside a comment |
| `jira-search-and-transitions` | JQL basics, `/rest/api/3/search/jql` with `nextPageToken`, field selection, listing and performing transitions and their screen fields |

The companion tool is [`apps/jiractl`](../../apps/jiractl/README.md): a CLI and MCP server
that writes comments as markdown and converts them to ADF, resolves `@name` mentions to
account ids, uploads attachments and reports the media id that embeds one in a comment,
searches with JQL and moves issues through transitions. The skills say where it covers a
case and where it does not.

In Claude Code the plugin also brings that MCP server's connection, `jira` (`.mcp.json`): with the
plugin enabled, a new session connects to `http://127.0.0.1:8766/jira/mcp`, or to `JIRA_MCP_URL`.
It is only the address. The service is [`apps/mcp-hub`](../../apps/mcp-hub/README.md) and must be
running; without it the skills work and the server shows as failed. Codex gets skills only: give it
the server in its own configuration.

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). Sites and keys in examples are placeholders
(`your-site.atlassian.net`, `PROJ-123`). A vendor changes its pages without notice: a
reference is a dated reading, not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
