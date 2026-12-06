# Gmail messages, parts and attachments: facts

Base: `https://gmail.googleapis.com/gmail/v1`. `userId` is an address or `me`.

## Methods

| Method | Request | Scopes (any one) |
|---|---|---|
| `messages.list` | `GET /users/{userId}/messages` | `mail.google.com`, `gmail.modify`, `gmail.readonly`, `gmail.metadata` |
| `messages.get` | `GET /users/{userId}/messages/{id}` | same four |
| `messages.attachments.get` | `GET /users/{userId}/messages/{messageId}/attachments/{id}` | `mail.google.com`, `gmail.modify`, `gmail.readonly` (not `gmail.metadata`) |

## messages.list

- `q`: Gmail search-box syntax; not allowed with `gmail.metadata`.
- `maxResults`: default 100, max 500. `pageToken` / `nextPageToken` to page.
- `includeSpamTrash`, `labelIds[]` (all must match).
- Response: `messages[]` with `id` and `threadId` only, `nextPageToken`, `resultSizeEstimate`.

## Search differences from the Gmail UI

- Dates in `q` are midnight PST on that date; pass epoch seconds for another timezone.
- No alias expansion; no thread-wide search.

## Search operators worth knowing

| Operator | Example |
|---|---|
| `has:attachment` | `has:attachment` |
| `filename:` | `filename:pdf`, `filename:report.csv` |
| `after:` / `before:` | `after:2026/11/01` (also `MM/DD/YYYY`) |
| `newer_than:` / `older_than:` | `newer_than:7d` (`d`, `m`, `y`) |
| `larger:` / `smaller:` / `size:` | `larger:10M`, `size:1000000` |
| `from:`, `subject:` | `from:someone@example.com` |
| `in:anywhere` | includes Spam and Trash |
| `has:drive`, `has:document`, `has:spreadsheet` | messages with Drive, Docs or Sheets links |

## messages.get `format`

| Value | Returns |
|---|---|
| `minimal` | id and labels only |
| `metadata` | id, labels, headers (`metadataHeaders[]` narrows them) |
| `full` | parsed body in `payload`; `raw` unused; not with `gmail.metadata` |
| `raw` | whole message in `raw`, RFC 2822, base64url; `payload` unused; not with `gmail.metadata` |

## Message and MessagePart

- Message: `id`, `threadId`, `labelIds`, `sizeEstimate`, `payload`, `raw`.
- MessagePart: `partId`, `mimeType`, `filename` (set only for attachments), `headers`
  (top-level part has `To`, `From`, `Subject`), `body`, `parts` (for `multipart/*`).
- `body` may be empty for container parts.

## MessagePartBody

- `attachmentId`: present when the content is a separate attachment; fetch it with
  `messages.attachments.get`. When absent, the full content is in `data`.
- `size`: bytes of the part's data, before encoding.
- `data`: base64url content; empty for containers and when `attachmentId` is set.
- `messages.attachments.get` returns a MessagePartBody.

## Size limits

- Personal Gmail: 25 MB per message to send. Workspace: the administrator sets the limits.
- Over the limit, Gmail removes the file and inserts a Google Drive link instead.

## Quota

| Item | Units |
|---|---|
| `messages.list` | 5 |
| `messages.get` | 20 (60 with `format` full, raw or html) |
| `messages.attachments.get` | 20 |
| Per user per project per minute | 6,000 |
| Per project per minute | 1,200,000 |

Exceeding it returns 403 (user rate limit exceeded); retry with exponential backoff.

## Sources (read on 2026-12-06)

- <https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages>
- <https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get>
- <https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list>
- <https://developers.google.com/workspace/gmail/api/reference/rest/v1/Format>
- <https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages.attachments>
- <https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages.attachments/get>
- <https://developers.google.com/workspace/gmail/api/guides/filtering>
- <https://developers.google.com/workspace/gmail/api/reference/quota>
- <https://support.google.com/mail/answer/7190>
- <https://support.google.com/mail/answer/6584>
