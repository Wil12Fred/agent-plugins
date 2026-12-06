---
name: gmail-attachments
description: >
  Use when getting the bytes of a Gmail attachment through the Gmail API, or finding the
  messages that carry one — walking the MIME part tree from messages.get, telling an
  attachmentId from inline body.data, calling messages.attachments.get, decoding base64url,
  choosing a q search (has:attachment, filename:, after:), or an attachment that is missing
  because Gmail turned it into a Drive link. Do not use for sending, labelling or deleting
  mail, for choosing the OAuth scope or client (see google-oauth-scopes-for-reading), for
  files linked from Drive (see drive-export-and-sheets), or for whose mailbox to read.
---

# Gmail attachments

Lines marked **[ours]** are engineering advice, not Google's statement.

Every scope that reads a body or an attachment is **restricted** (`gmail.readonly` at the
least); setting that up is `google-oauth-scopes-for-reading`. `gpull gmail attachments` and
`gpull gmail download` do everything below with `gmail.readonly` only.

## Find the message

`messages.list?q=…` takes Gmail's search syntax, with differences:

- `has:attachment filename:pdf after:2026/11/01` works, but **dates mean midnight Pacific
  time**. For an exact window use epoch seconds: `after:1793491200 before:1793577600`.
- No alias expansion and no thread-wide search.
- The list returns only `id` and `threadId`; each message needs its own `messages.get`.
- `q` is refused under `gmail.metadata`.
- An attachment over the sender's limit (25 MB for personal Gmail; set by the admin on
  Workspace) is replaced by a Drive link, so the message has **no attachment part**: search
  `has:drive` and fetch the file from Drive instead.

## Walk the part tree

`messages.get?format=full` returns `payload`, a tree of MIME parts. A part with a `filename`
is an attachment; containers (`multipart/*`) have `parts` and an empty body.

- `body.attachmentId` present → the bytes are elsewhere: call
  `GET /gmail/v1/users/me/messages/{messageId}/attachments/{attachmentId}`.
- `body.attachmentId` absent → the whole content is already in `body.data`.
- [ours] Walk the tree recursively; do not stop at the second level. Attachments sit inside
  `multipart/mixed` → `multipart/related` and forwarded messages nest deeper.
- [ours] Use `fields=` to ask only for `filename,mimeType,body/attachmentId,body/size` per
  level; a `full` message can be megabytes of HTML. `format=full` costs 60 quota units against
  20 for `minimal` or `metadata`.
- `format=raw` returns the whole RFC 2822 message base64url-encoded in `raw`. [ours] Use it
  when you need the original MIME (signatures, exact headers) and parse it yourself.

## Decode

`data` (in a part or in the attachments response) is **base64url**. [ours] Add `=` padding
before decoding with a strict decoder; Gmail omits it. `body.size` is the decoded byte count:
compare it with what you wrote.

## Traps

- [ours] An attachment id belongs to its message. Using it with another message id fails or
  returns no `data`.
- [ours] A filename comes from the sender. Keep only the basename and scrub it before writing
  to disk: `../` and absolute paths are possible.
- [ours] Inline images can carry an `attachmentId` and a `filename` like any attachment; filter
  on `Content-Disposition` if you only want real attachments.
- Quota: 6,000 units per user per minute; `attachments.get` is 20. Over it, Gmail answers 403
  rate-limit; back off exponentially.

Methods, fields, operators and quotas with their sources:
[`references/messages-and-parts.md`](references/messages-and-parts.md).
