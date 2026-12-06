# JIRA Cloud comments and attachments

## Versions and authentication

- v2 and v3 offer the same operations; **v3 adds ADF** for comment bodies (including
  comments inside issue, issue-link and transition requests), worklog comments,
  `description`, `environment` and textarea custom fields. Single-line text fields take
  a string. In v2 the comment `body` is a string.
- In a field configuration, text fields use the **wiki renderer** by default; it can be
  switched to plain text per field.
- Scripts: Basic auth with `email:api_token`, base64, in `Authorization: Basic …`.
  Password authentication is deprecated. JIRA sends no authentication challenge, so the
  header must be sent up front. Repeated failures can trigger a CAPTCHA that blocks REST
  logins (`X-Seraph-LoginReason: AUTHENTICATION_DENIED`).
- OAuth 2.0 (3LO) apps call `https://api.atlassian.com/ex/jira/<cloudId>/rest/api/3/…`;
  Basic auth calls `https://your-site.atlassian.net/rest/api/3/…`.
- Every response carries `X-AAccountId`: the account the call ran as.
- Errors come as `{"errorMessages": [...], "errors": {"field": "message"}}`.

## Comments

| Call | Notes |
|---|---|
| `GET /rest/api/3/issue/{key}/comment` | `startAt`, `maxResults` (default 100), `orderBy` = `created`/`-created`; `expand=renderedBody` adds HTML |
| `POST /rest/api/3/issue/{key}/comment` | `body` (ADF), optional `visibility` (`type` `role` or `group`), `properties`. 201; 400 invalid; 404 issue missing **or not visible**; 413 per-issue comment or attachment limit |
| `PUT /rest/api/3/issue/{key}/comment/{id}` | full `body`; `notifyUsers` (default true). Needs *Edit all comments*, or *Edit own comments* for your own. A child comment's visibility cannot be changed (400) |

Adding needs *Browse projects* and *Add comments*.

## Attachments

- `POST /rest/api/3/issue/{key}/attachments`: `multipart/form-data`, the part **must** be
  named `file`, and the request **must** carry `X-Atlassian-Token: no-check` or it is
  blocked (XSRF protection applies to every multipart operation).
- Response: a JSON **array**, one entry per file, each with `id` and a `content` URL.
- 413: over the maximum attachment size, more than 60 files, or the per-issue limit.
  Needs *Browse projects* and *Create attachments*.
- `GET /rest/api/3/attachment/content/{id}` answers **303** with the download URL in
  `Location`; `redirect=false` returns the bytes directly (200, or 206 with `Range`).

## Showing a file inside a comment

An ADF `media` node displays a file in the comment; its `id` is a media services id,
which the attachment API does not return as a field.

[ours] jiractl obtains it by requesting the attachment's `content` URL **without following
the redirect** and reading the UUID out of the `Location` path (`…/file/<uuid>/…`). This is
observed behaviour, not a documented contract: if the redirect target changes, `jiractl
attach` reports `media_id: null` and the file stays only in the panel. The inline card
points at the same file, so deleting the panel attachment breaks it.

[ours] When the reader just needs the file, name it in the comment and leave it in the
panel; embed only what must be seen in place.

## Sources (read on 2026-12-06)

- https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/
- https://developer.atlassian.com/cloud/jira/platform/rest/v2/intro/
- https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-comments/
- https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-attachments/
- https://developer.atlassian.com/cloud/jira/platform/basic-auth-for-rest-apis/
- https://developer.atlassian.com/cloud/jira/platform/swagger-v3.v3.json
- https://support.atlassian.com/jira-cloud-administration/docs/add-edit-and-delete-a-field-configuration/
