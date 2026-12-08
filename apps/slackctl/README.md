# slackctl

The whole Slack Web API from the terminal. Every Slack method has the same shape —
`POST https://slack.com/api/<method>` with form-encoded arguments — so `slackctl` calls any
of them by its own name, and its arguments are flags with the API's own names:

```bash
slackctl conversations.history --channel C123 --limit 200 --paginate
slackctl chat.update --channel C123 --ts 1712345678.000100 --text "fixed" --confirm-prod-write
slackctl chat-post-message --channel C123 -F 'blocks=@blocks.json' --confirm-prod-write
slackctl upload report.pdf --channel C123 --thread-ts 1712345678.000100 --confirm-prod-write
```

| Command | What it does |
|---|---|
| `slackctl <method> …` | Call a method: `chat.postMessage` or `chat-post-message`. Same as `api call`. |
| `api list [words] [--writes]` | The methods, from Slack's published description |
| `api describe <method>` | Its arguments, which are required, and its documentation page |
| `api call <method> …` | Call it explicitly |
| `api spec [--refresh]` | Where the description is cached, and how many methods it has |
| `upload <file>` | A file in Slack's three calls (`files.getUploadURLExternal`, the bytes, `files.completeUploadExternal`) |

## Arguments

- `--name value` — an argument by its Slack name (`--channel`, `--thread_ts`).
- `-f key=value` — the same, always text. `-F key=value` — typed: `true`, `false`, `null`,
  integers, JSON (`-F 'blocks=[…]'`), or `@file` for a file's text.
- `--input args.json` — every argument from a JSON object (`-` reads stdin).
- Anything that is not text (`blocks`, `attachments`) is sent JSON-encoded, as Slack expects.

Reserved, never sent: `--as user|bot`, `--dry-run` (print what would be sent), `--paginate`
(follow `response_metadata.next_cursor`, or a search's pages, and join the results), and
`--confirm-prod-write`.

## Reads and writes

A method whose last part reads (`list`, `info`, `history`, `replies`, `get…`, `search…`,
`lookup…`, `test`…) runs directly, and a rate limit (`429`) is waited out and repeated.
**Everything else is a write and needs `--confirm-prod-write`**: somebody else sees it, and it
cannot be un-sent. A write is never repeated, because one that got no answer may have happened.

## Tokens

| `--as` | Token | Posts as |
|---|---|---|
| `user` (default) | `SLACK_TOKEN` (`xoxp-…`), or the keyring entry named by `SLACK_KEYRING_SERVICE` and `SLACK_KEYRING_ACCOUNT` | the person |
| `bot` | `SLACK_BOT_TOKEN` (`xoxb-…`) | the app |

Nothing has a default, and no token is ever printed: an error names the variable to set.
Slack decides what a token may do by its scopes; a `missing_scope` error says which were
`needed` and which were `provided`.

## The description is old, and that is fine

Slack stopped updating its OpenAPI document, so it describes about 170 methods and lacks the
newest. It is downloaded once to `$XDG_CACHE_HOME/slackctl/openapi/` and used for help and
warnings only: **a dotted name it does not know is still sent**, with a warning, and an argument
it does not list is passed through. Slack's answer is the authority.
