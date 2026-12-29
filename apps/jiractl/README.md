# jiractl

JIRA Cloud from the terminal. Read tickets, post comments **written as markdown
and rendered as ADF**, attach evidence and embed it inline, mention people by
name rather than by account id.

```bash
uvx --from apps/jiractl jiractl --json get PROJ-123
```

| Command | |
|---|---|
| `get` / `search` | one issue; JQL, or a saved `--profile` |
| `comment` | post a comment authored as markdown — the ADF conversion is the point |
| `comments` | list an issue's comments; `--body` prints what they say |
| `assign` | give an existing issue an owner |
| `mcp` | serve these commands as MCP tools |
| `transitions` / `transition` | see and move the workflow |
| `whois` | resolve a person to the `accountId` a mention needs |
| `whoami` | the account the token belongs to — who every write is made as |
| `attach` / `attachments` | upload a file and get the media id that embeds it *inside* a comment |
| `projects` | the projects you can see |
| `adf` | convert markdown to ADF and print it, to review before posting |
| `create` | create an issue, assignee required |
| `<operation>` | **any** REST operation by its name — see *Every other operation* below |
| `api list` / `describe` / `call` / `request` / `spec` | find an operation, read its parameters, call it, or send any method and path |

Global `--json` before the subcommand.

## Every other operation

The commands above are the work done every day. Everything else JIRA's REST API can do is
reachable under the API's own names, from Atlassian's published OpenAPI documents, downloaded
once to `$XDG_CACHE_HOME/jiractl/openapi/`:

```bash
jiractl api list comment --writes                  # operations about comments that write
jiractl api describe update-comment                # method, path, parameters, body fields
jiractl update-comment --issueIdOrKey PROJ-1 --id 10001 --input body.json --confirm-prod-write
jiractl get-comments --issueIdOrKey PROJ-1 --paginate
jiractl create-sprint --api software -f name="Sprint 9" -F originBoardId=12 --confirm-prod-write
jiractl api request GET /rest/api/3/serverInfo     # anything, described or not
```

- An operation is its `operationId` in kebab case (`addComment` → `add-comment`); either works.
  Our own commands win a name, so `jiractl comment` stays the markdown one.
- Parameters keep the API's names: `--issueIdOrKey`, `--expand`. A list parameter is repeated.
- The body: `-f key=value` (text), `-F key=value` (typed: `true`, numbers, JSON, `@file`),
  `a[b][c]=` nests and `a[]=` appends; or `--input file.json` whole (`-` is stdin).
- `--api platform|software|service-desk`, and `--version 2` for the platform's v2.
- `--paginate` follows `nextPageToken` or `startAt`/`total` and joins the results.
- **Every write needs `--confirm-prod-write`**; `--dry-run` prints the exact request instead.
- Only JSON bodies: a multipart operation (an attachment) is refused with a pointer to `attach`.

## Configuration

| | |
|---|---|
| `JIRA_SITE` | the host only, e.g. `acme.atlassian.net` |
| `JIRA_EMAIL` | the account the token belongs to — Basic auth pairs the two |
| `JIRA_TOKEN` | an API token, or store it in the keyring as `atlassian`/`api-token` |

**None has a default.** A JIRA client that guesses a site reports "issue not
found" for a ticket that exists, which is the worst answer available because it
looks like a real one.

### The project's names: `.jiractl.toml`

At the project root, or wherever `JIRACTL_CONFIG` points. People and queries a project
uses all the time, and nothing else: **the site and the token are never read from it**,
because a file in whatever repository you stand in must not decide where a token is sent.

```toml
[aliases.support]
account_id = "..."
name = "@Support"

[profiles.mine]
jql = "project = PROJ AND assignee = currentUser()"
pending = 'status != "Done"'      # added by --pending
order = "updated DESC"
```

## MCP

```json
{"mcpServers": {"jiractl": {"command": "jiractl", "args": ["mcp"]}}}
```

Read-only: `jira_get`, `jira_search`, `jira_comments`, `jira_transitions`,
`jira_attachments`, `jira_projects`, `jira_whois`, `jira_whoami`. With `--allow-writes` it also lists
`jira_comment`, `jira_transition`, `jira_assign` and `jira_create`; each one rehearses
unless the call passes `confirm: true`. Start it in the project, so its `.env` and
`.jiractl.toml` are the ones found.

Every other operation of the published documents, the same ones `jiractl api` reaches:

| Tool | What it does |
|---|---|
| `jira_api_list` | Operations matching some words (`text`), each with `reads`; `api`, `version`, `writes` (only writes), `limit` (50) |
| `jira_api_describe` | One operation (`name`): method, path, `reads`, parameters, body fields |
| `jira_api_call` | Run one: `name`, `params` (path, query and header parameters by the API's names; a list repeats), `body` (JSON), `api`, `version`, `paginate`, `output_mode` (`json` or `binary`) and `output_path` |

`jira_api_call` runs an operation whose `reads` is true (a GET, or one named for reading,
like a POST search). Any other is refused on a read-only server, `confirm` or not; with
`--allow-writes` it rehearses (`dry_run` and the request) unless `confirm: true`, the same
gate as the write tools. mcp-hub serves the read-only server at `/jira/mcp`.

## Why the ADF part is worth having

JIRA Cloud's comment API does not take text. It takes **ADF** — a nested
document tree where a bold word, a link, a code block and a mention are each a
different node shape. Writing that by hand is how a comment ends up as one
unstyled paragraph with a raw URL in it.

`jiractl comment --file notes.md` converts markdown to ADF: headings, lists,
tables, code blocks, links, and `@name` mentions resolved to account ids. `adf`
prints the tree without posting, so you can look before you send.

It also handles the thing that is genuinely obscure: **embedding an attachment
*inside* a comment**. Uploading a file puts it in the issue's attachment panel;
showing it in the comment body needs the file's *media id*, which is not in the
upload response — it comes from a redirect on the content URL. `attach` does
that lookup and reports the id.

## Development

```bash
cd apps/jiractl
uv sync && uv run pytest                  # 80 offline
uv run pytest -m integration              # 4, need JIRA_SITE and a token
uv run ruff check src tests && uv run mypy src
```

## Provenance

Extracted from a private repository. The coupling was one company's JIRA host,
hardcoded in two URL builders; everything else — the ADF conversion, the mention
resolution, the media-id lookup — never knew whose JIRA it was.

Four tests moved from the default run to `-m integration`. They shell out to the
binary and resolve an assignee, which is an API call, so they were only ever
"unit" tests because a configured `.env` happened to sit next to them.
