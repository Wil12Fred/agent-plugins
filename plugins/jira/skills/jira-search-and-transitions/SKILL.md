---
name: jira-search-and-transitions
description: >
  Use when finding JIRA Cloud issues with JQL through REST or jiractl — writing a bounded
  query, calling /rest/api/3/search/jql, paging with nextPageToken, choosing fields — or
  when moving an issue through its workflow: listing the transitions available now,
  performing one, and filling the fields its screen requires. Do not use for writing
  comment bodies, mentions or attachments (use jira-adf-and-comments), for changing a
  workflow's design as an administrator, for JIRA Data Center or Server, or for which
  statuses one project uses — that is the project's own documentation.
---

# JIRA Cloud: JQL search and transitions

Lines marked **[ours]** are engineering advice, not Atlassian's statement. Keys are
placeholders: `PROJ-123`.

## Search

- Use **`GET` or `POST /rest/api/3/search/jql`**. The old `/rest/api/3/search` (and v2)
  is marked *currently being removed*. [ours] Code still calling it is broken or about to be.
- The query must be **bounded**: at least one `field operator value` restriction.
  `order by key` alone is rejected; `project = PROJ order by key` is fine.
- **Fields default to `id` only** — unlike `GET /issue/{key}`, which returns all.
  Ask: `fields=summary,status,assignee`. `*all`, `*navigable`, and `-field` to exclude work.
- **Paging is by token.** Send the response's `nextPageToken` back; its absence marks the
  last page. There is no `startAt`, and the response carries **no `total`**: use
  `POST /rest/api/3/search/approximate-count` for an estimate. Tokens expire after 7 days.
- `maxResults` defaults to 50; the server may return fewer when many fields are asked.
- Results can lag a recent write; `reconcileIssues` (up to 50 ids) asks for those issues
  to be consistent.
- A 200 with no issues can mean "none you may browse". Results only include issues the
  caller has *Browse projects* on.

JQL rules (quoting, reserved words, `currentUser()`, precedence): [`references/jql.md`](references/jql.md).
Endpoint detail: [`references/search-api.md`](references/search-api.md).

## Transitions

1. `GET /rest/api/3/issue/{key}/transitions?expand=transitions.fields` — what the caller
   can do **from the current status**, each with `id`, `name`, `to`, `hasScreen` and the
   screen's `fields` (each with `required`, `allowedValues`).
2. `POST /rest/api/3/issue/{key}/transitions` with `{"transition": {"id": "…"}}` plus
   the screen's values in `fields` or `update` — never the same field in both. **204** on
   success.

Traps:

- **Transition ids, not status names.** The id is per workflow; [ours] look it up every
  time instead of hard-coding it.
- **An empty list is not "no workflow".** Without *Transition issues* the list is empty;
  asking for an id that is unavailable from this status also returns an empty list.
- **Screen fields.** A field **not on the screen** in `fields`/`update` is a 400, as is
  any otherwise invalid request. [ours] Expect a missing `required` screen field to fail
  the same way; read the `errors` object, which names fields.
- **A comment on the transition** goes in `update.comment[].add.body`, as ADF in v3.
- `PUT /issue/{key}` (edit) **ignores** status: a transition is the only way.

Detail: [`references/transitions.md`](references/transitions.md).

## With jiractl

`jiractl search "<jql>" --limit N` returns **one page** (default 50; fields summary,
status, assignee) — it does not follow `nextPageToken`; [ours] narrow the JQL rather
than raise the limit past a page. `jiractl transitions PROJ-123` lists ids and names;
`jiractl transition PROJ-123 --to <id> --confirm-prod-write` sends **only the id**, so a
transition with required screen fields fails there: send that one with REST and the
fields with the gateway: `jiractl do-transition --issueIdOrKey PROJ-123 --input body.json
--confirm-prod-write`, the body holding `transition.id` and the `fields` its screen requires.
Every REST operation is reachable that way, by its `operationId` in kebab case
(`jiractl api describe <name>` for its parameters); `--paginate` follows `nextPageToken`,
so `jiractl search-and-reconsile-issues-using-jql --jql "<jql>" --paginate` returns every page.
The MCP server exposes `jira_search` and `jira_transitions` read-only, and `jira_transition`
with `--allow-writes`.

## References

- [`references/jql.md`](references/jql.md) — clauses, quoting, reserved words, bounded queries, text search.
- [`references/search-api.md`](references/search-api.md) — `/search/jql` parameters, paging, fields, expand, the removed endpoint.
- [`references/transitions.md`](references/transitions.md) — listing, performing, screen fields, errors, permissions.
