# Finding the accountId a mention needs

## `GET /rest/api/3/user/search`

- `query` matches the **prefix** of `displayName` or `emailAddress` (`query=sam` finds
  "Sam Lee" and `samuel@example.com`). Or `accountId` (exact match), or `property`. One of
  the three is required; `query` and `accountId` together is a 400.
- Returns **active** users only, filtered first, then paged (`startAt`, `maxResults`
  default 50) up to the thousandth user.
- Needs the *Browse users and groups* global permission. **Without it, or anonymously,
  the result is empty** rather than an error.
- Privacy settings apply: a user's email can be hidden.
- 429 is possible: user search has its own tenant-wide rate limit on top of the normal
  one; honour `Retry-After`.

## The caller

- `GET /rest/api/3/myself` returns the account the credentials belong to.
- Every response's `X-AAccountId` header carries the same id.

## In ADF

`{"type": "mention", "attrs": {"id": "<accountId>", "text": "@Display Name"}}` — `id`
is the account ID; `text` is only what is shown.

## [ours]

- A name typed in the comment text is plain text, not a mention; nobody is notified.
- Several active matches: stop and ask which person, rather than picking the first.
- jiractl resolves `--mention` against a project alias file first, then accepts a
  literal accountId, then user search; it refuses zero or several matches.
  `jiractl whois` shows the lookup, `jiractl whoami` the token's own account.

## Sources (read on 2026-12-06)

- https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-user-search/
- https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-myself/
- https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/nodes/mention/
