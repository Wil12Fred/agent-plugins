---
name: jira-adf-and-comments
description: >
  Use when writing to JIRA Cloud through REST: posting or editing a comment, building
  an Atlassian Document Format (ADF) body with headings, lists, code, tables or links,
  mentioning someone (which needs their accountId), uploading an attachment, or showing
  a file inside a comment — and when a v3 write fails because a plain string was sent
  where ADF is expected. Covers what the companion jiractl does for each. Do not use for
  JQL search or moving an issue through its workflow (use jira-search-and-transitions),
  for JIRA Data Center or Server, for Confluence storage format, or for one project's
  comment conventions — that is the project's own documentation.
---

# JIRA Cloud: ADF comments, mentions and attachments

Lines marked **[ours]** are engineering advice, not Atlassian's statement. Sites and keys
are placeholders: `your-site.atlassian.net`, `PROJ-123`.

## v3 takes a document, v2 takes a string

The same operations exist in v2 and v3. **v3** takes ADF in comment bodies (also inside
issue, issue-link and transition requests), worklog comments, `description`,
`environment` and multi-line (textarea) custom fields. Single-line text fields take a
string in both. **v2** takes a string, rendered by the field's renderer (wiki by default).

So a plain string in a v3 comment `body` is not a valid request; the documented answer
for an invalid add-comment request is **400**. [ours] Expect the field named in the
error's `errors` object and nothing posted. Fix it by wrapping the text in a document,
not by switching to v2: wiki markup renders differently and its mentions are not ADF
nodes.

The smallest valid body:

```json
{"type": "doc", "version": 1, "content": [
  {"type": "paragraph", "content": [{"type": "text", "text": "Hello"}]}]}
```

## Shapes that go wrong

- Block nodes have `content`; inline nodes (`text`, `mention`, `hardBreak`, `emoji`,
  `inlineCard`, …) do not. Text sits inside a paragraph, never directly in `doc` or a
  `listItem`.
- Bold, italic, inline code, links are **marks** on a text node: `{"type":"link",
  "attrs":{"href":…}}`, not separate nodes.
- A `codeBlock` holds text nodes **without marks**; `attrs.language` is optional.
- A table is `table` → `tableRow` → `tableHeader`/`tableCell` → paragraph. Tables do
  not render on mobile.
- A mention is `{"type":"mention","attrs":{"id":"<accountId>","text":"@Name"}}`. The `id`
  is an **accountId**, never a name or an email.

Node reference: [`references/adf.md`](references/adf.md).

## Mentions need a lookup

`GET /rest/api/3/user/search?query=…` matches the start of display name or email and
returns **active** users. Without the *Browse users and groups* permission the result is
**empty**, not an error. [ours] An empty answer is "can't see", not "nobody": say so.
Several matches: ask which one. Detail: [`references/users-and-mentions.md`](references/users-and-mentions.md).

## Attachments

- `POST /rest/api/3/issue/{key}/attachments`, **multipart**, part name **`file`**, header
  **`X-Atlassian-Token: no-check`** — without it the upload is blocked by XSRF protection.
  413 means a size or count limit (more than 60 files, per-issue limits).
- An upload lands in the attachment panel. Showing it **inside** the comment needs an ADF
  `media` node (in `mediaGroup` or `mediaSingle`) whose `id` is a **media id**, not the
  attachment id. [ours] A link to the issue is enough when the reader only needs to
  find the file.

Detail, and how jiractl finds the media id: [`references/comments-and-attachments.md`](references/comments-and-attachments.md).

## With jiractl

`jiractl adf --file note.md` prints the ADF without posting; `jiractl comment PROJ-123
--file note.md --mention "Name" --attach out.csv` converts markdown (headings, flat lists,
tables, fenced code, links, quotes, rules), resolves each `--mention` and puts them in a
first paragraph, uploads and embeds each attachment. Writes rehearse unless
`--confirm-prod-write` is given. It has **no edit-comment command**: use `PUT
…/comment/{id}` with a full ADF body.

## References

- [`references/adf.md`](references/adf.md) — document root, node and mark list, the rules for text, code, lists, tables, media.
- [`references/comments-and-attachments.md`](references/comments-and-attachments.md) — v2/v3, add, edit and list comments, auth, attachments, inline media.
- [`references/users-and-mentions.md`](references/users-and-mentions.md) — user search, permissions, privacy, the accountId of the token.
