# google-workspace

3 skills about reading Google Workspace data through its APIs, written from public documentation
only. Each `SKILL.md` holds the decisions and traps; `references/` holds the facts, every page
ending in its sources and the day they were read.

| Skill | Answers |
|---|---|
| `google-oauth-scopes-for-reading` | sensitive against restricted scopes, when verification is not needed, the Testing status and its 7-day refresh tokens, the desktop loopback flow, admin app-access controls, where a token may live |
| `gmail-attachments` | `messages.get` formats, the MIME part tree, `body.attachmentId` against inline `body.data`, `messages.attachments.get`, base64url, search operators, quota costs |
| `drive-export-and-sheets` | `files.export` and its 10 MB limit, export MIME types, `files.get?alt=media`, shared drives, reading one tab with `spreadsheets.values.get`, the scope each needs |

The read side has a companion CLI, [`gpull`](../../apps/gpull): `gpull auth status` reports
which scopes a token holds, `gpull auth consent` runs the desktop OAuth flow once and keeps
the refresh token in the OS keyring, `gpull gmail attachments` / `download` fetch an
attachment's bytes, and `gpull drive download` exports a private Sheet or downloads a Drive
file. It writes nothing to Google.

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). A vendor changes its pages without notice: a
reference is a dated reading, not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
