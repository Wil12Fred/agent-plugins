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
| `mcp` | Serve the reading methods as MCP tools on stdio (see below) |
| `thread <link>` | The whole thread a message's link is in, oldest first; `--names` adds each author's name |
| `download <link> --to DIR` | A message's files, or its thread's with `--thread`; a file id works too |
| `find-user <text>` / `find-channel <text>` | By email, id or part of a name, whatever the accents and the case |
| `dm <person> <text>` | Write to one person. A name several people have sends nothing and lists them |
| `purge <channel>` | Delete what the app and the person wrote there (see below) |
| `apps list` / `apps example` | The configured apps and which tokens are set; a commented file |
| `upload <file>` | A file in Slack's three calls (`files.getUploadURLExternal`, the bytes, `files.completeUploadExternal`) |

## Arguments

- `--name value` — an argument by its Slack name (`--channel`, `--thread_ts`).
- `-f key=value` — the same, always text. `-F key=value` — typed: `true`, `false`, `null`,
  integers, JSON (`-F 'blocks=[…]'`), or `@file` for a file's text.
- `--input args.json` — every argument from a JSON object (`-` reads stdin).
- Anything that is not text (`blocks`, `attachments`) is sent JSON-encoded, as Slack expects.

Reserved, never sent: `--as user|bot|app|config`, `--app NAME`, `--dry-run` (print what would be sent), `--paginate`
(follow `response_metadata.next_cursor`, or a search's pages, and join the results), and
`--confirm-prod-write`.

Paging stops at 100 pages. The answer then has `"truncated": true` and, in `next`, the argument
that goes on from there (`--cursor …`).

## Reads and writes

A method whose last part reads (`list`, `info`, `history`, `replies`, `get…`, `search…`,
`lookup…`, `test`…) runs directly. **Everything else is a write and needs
`--confirm-prod-write`**: somebody else sees it, and it cannot be un-sent.

What is repeated, up to three times: a rate limit (`429`), by reads and writes, since Slack did
nothing (a wait over 60 s is told, not slept); and a connection that never opened. A write that
was sent and got no answer is **never** repeated, because it may have happened.

Some names look like reads and are not, so they count as writes: `files.getUploadURLExternal`
reserves an upload, and `oauth.access`, `oauth.token`, `oauth.v2.access`, `oauth.v2.exchange`,
`openid.connect.token` and any method ending in `access`, `exchange` or `token` hand out
credentials. A method name is dotted segments of letters, digits and underscores. Any other
name (`chat.postMessage#.list`) is refused before a URL is built.

## Editing what was posted

- **Fix wording with `chat.update`**, never delete and post again: the update keeps the `ts`,
  the thread and its replies, and a repost orphans them. A user token edits or deletes only
  what that same identity wrote.
- **Write Slack's mrkdwn, not Markdown:** `*bold*` with one asterisk, `• ` for bullets, links
  as `<url|label>`.
- **An edit does not run auto-linking again.** A bare URL that an edit brings in stays plain
  text; write it as `<url>`.
- **The claude.ai Slack connector adds a "Sent using" footer** to the text of what it posts,
  on the same line as the last paragraph, not on a line of its own. Removing "the last line"
  removes that paragraph. Remove the substring, then read the message back with
  `conversations.replies` or `conversations.history` and check what survived: an edit is live
  the moment it lands. Posting with your own token through `slackctl` adds nothing.

## Tokens, and several apps

| `--as` | Variable | Who acts |
|---|---|---|
| `user` (default) | `SLACK_TOKEN` (`xoxp-…`), or the keyring entry named by `SLACK_KEYRING_SERVICE` and `SLACK_KEYRING_ACCOUNT` | the person |
| `bot` | `SLACK_BOT_TOKEN` (`xoxb-…`) | the app |
| `app` | `SLACK_APP_TOKEN` (`xapp-…`) | the app itself: it opens Socket Mode connections |
| `config` | `SLACK_CONFIG_TOKEN` (`xoxe.…`) | whoever may edit the app's manifest |

`apps.connections.*` goes with `app` and `apps.manifest.*` with `config` unless `--as` says
otherwise: Slack accepts no other. Their answers can hold a connection address or the app's
credentials, so do not paste them anywhere.

With several apps, `$XDG_CONFIG_HOME/slackctl/config.toml` (or `SLACKCTL_CONFIG`) names each one and
says **where** its tokens are. A token written in the file itself is refused:

```toml
default = "support"                    # optional

[apps.support]
bot = "env:SUPPORT_BOT_TOKEN"
app = "keyring:support-slack/app"      # service/account, read with secret-tool

[apps.sales]
bot = "env:SALES_BOT_TOKEN"
```

The app is `--app`, else `SLACKCTL_APP`, else `default`, else the variables above. A named app uses
its own tokens only: one it lacks is an error, because falling back would act as another app.

No token is ever printed: an error names what to set. Slack decides what a token may do by its
scopes; a `missing_scope` error says which were `needed` and which were `provided`.

## Emptying a channel

```bash
slackctl purge C123 --dry-run                            # {"delete": 41, "leave": 7}
slackctl purge C123 --expect 41 --confirm-prod-write
```

It cannot be undone, so it deletes only what this app and this person wrote, never anybody else's
even when the token could, and only if the number is still the one the rehearsal gave. Replies go
before the message they hang from.

## The description is old, and that is fine

Slack stopped updating its OpenAPI document, so it describes about 170 methods and lacks the
newest. It is downloaded once to `$XDG_CACHE_HOME/slackctl/openapi/` and used for help and
warnings only: **a dotted name it does not know is still sent**, with a warning, and an argument
it does not list is passed through. Slack's answer is the authority.

## MCP: reads only

`slackctl mcp` on stdio, or mcp-hub at `/slack-api/mcp` (entry point `agent_plugins.mcp`
named `slack-api`):

| Tool | What it does |
|---|---|
| `slack_api_list` | Methods matching some words (`text`), each with `reads`; `writes` (only writes), `limit` (50) |
| `slack_api_describe` | One method: its arguments, which are required, `reads`, its documentation page |
| `slack_api_call` | Run a method that reads: `method`, `args` (by Slack's names; non-text sent JSON-encoded), `paginate` |
| `slack_thread` | A whole thread from a `link`; `names` |
| `slack_find_user`, `slack_find_channel` | People or channels by `text` |

A method that writes is refused before a token is read, whatever is passed: posting, editing
and reacting go through the slack-bridge channel tools (`slack_reply`, `slack_edit`), which
check what is said and where, or through `slackctl <method> … --confirm-prod-write` in a
terminal. There is no `--allow-writes`. `token` is never an argument: `as` (`user` or `bot`) and `app`
choose it, in every tool that calls Slack. The `app` and `config` tokens are not offered here.

## From Python

`slack-bridge` and `review-monitor` use it as a library: `client.Slack(config.token("bot", "support"))`, then `.call(method, args,
reads=…)`, `client.every_page(…)` or the functions of `slackctl.work`. One `Slack` keeps one connection.

## Not done

- Every test uses a fake Slack. Against a real one, only what `slack-bridge` does has been run:
  reading a channel and posting as the bot.
- It opens no socket; `apps.connections.open` only gives the address of one.

## Development

```bash
cd apps/slackctl
uv sync && uv run pytest                  # 88 offline
uv run ruff check src tests && uv run mypy src
```
