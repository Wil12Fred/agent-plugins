# gitlabctl

The whole GitLab REST API v4 from the terminal, configured by `GITLAB_HOST` and `GITLAB_TOKEN`
and shaped like `jiractl` and `slackctl`: every operation of GitLab's published OpenAPI document
by its own name, anything else by method and path, pages joined, writes guarded.

```bash
gitlabctl api list merge requests notes            # find an operation
gitlabctl api describe post-api-v4-projects-id-merge-requests-merge-request-iid-notes
gitlabctl get-api-v4-projects-id-merge-requests --id group/project --state opened --paginate
gitlabctl post-api-v4-projects-id-merge-requests-merge-request-iid-notes \
    --id group/project --merge_request_iid 12 -f body="Looks good" --confirm-prod-write
gitlabctl api request GET /user                     # anything, described or not
gitlabctl repos --group my-group --workspace ~/src
gitlabctl reviews --since 2026-01-01 --ticket-pattern '[A-Z][A-Z0-9]+-[0-9]+'
```

| Command | What it does |
|---|---|
| `gitlabctl <operation> …` | Run an operation by name: `get-api-v4-user` or its `operationId`, `getApiV4User`. Same as `api call`. |
| `api list [words] [--writes]` | The operations whose name, path, summary or tag contain every word |
| `api describe <op>` | Method, path, whether it reads, parameters, body fields |
| `api call <op> …` | Run it explicitly |
| `api request METHOD PATH …` | Any request under `/api/v4`, described or not |
| `api spec [--refresh]` | Where the document is cached, its version, how many operations |
| `repos --group G [--group G2 …]` | Every project of the groups and their subgroups; `--workspace DIR` says which are cloned there; `--include-archived`; `--format table\|markdown` |
| `reviews --since DATE [--until DATE]` | The merge requests the token's user reviewed; `--ticket-pattern REGEX` extracts ticket keys |
| `mcp` | Serve the reads as MCP tools on stdio (see below) |

Our own commands win a name over an operation. `--json` goes before the subcommand.

## Arguments

- `--name value`: a path or query parameter by the API's name (`--id`, `--merge_request_iid`,
  `--state`). A project's `--id` may be its full path, `group/sub/project`, or that path
  already encoded as GitLab's docs write it, `group%2Fsub%2Fproject`: either is sent as one
  encoded segment, never encoded twice. A value that decodes to `.` or `..` is refused. A
  repeated parameter is a list.
- `-f key=value` (text) and `-F key=value` (typed: `true`, numbers, JSON, `@file`) build the
  JSON body; `a[b]=` nests, `a[]=` appends. Or `--input body.json` whole (`-` is stdin).
- `--paginate` follows every page and joins the results into one list (100 a page unless
  `--per_page` says otherwise; it stops at 500 pages and says so).
- `--dry-run` prints the exact request instead of sending it; `--confirm-prod-write` sends a write.

`api request` paths are relative to `/api/v4` (`/user`; a leading `/api/v4` is accepted too) and
are refused when they could go anywhere else: no scheme or host (`//host`, `https://…`), no `.`
or `..` segment (decoded, also `%2e%2e` and `%252e%252e`), no `?`, `#`, backslash, space or
control character. Query parameters go as `--name value`.

## Reads and writes

The HTTP method decides, because this is REST and every GitLab `operationId` begins with its
method: **GET and HEAD read; POST, PUT, PATCH and DELETE write** and need
`--confirm-prod-write` (1 087 of the 1 973 operations). A read that fails with 429 or 5xx is
retried (waiting what a `Retry-After` asks, up to 30 seconds); **a write is never repeated**, because one that got no answer may have happened.
`--paginate` is refused on a write.

GETs that are reads but are not innocent, so look before you run one in a loop:

- some act on the server: `GET /projects/:id/repository/archive` builds an archive, and the
  package and artifact downloads count as downloads;
- some return secrets to a token allowed to see them: CI/CD variables
  (`/projects/:id/variables`, `/groups/:id/variables`, with their values), pipeline trigger
  tokens, runner and access-token listings. The MCP server offers these too, since they are
  reads; give it a token whose scope you are content for an agent to use.

An answer that is JSON is printed as data, a text answer (a raw file, a job log) as text with
the token removed, a HEAD as its status and headers. A binary answer (an archive, an artifact)
is refused rather than printed: download it with a tool that writes files. Bodies are JSON only:
the 53 operations that take `multipart/form-data` (uploads) refuse a body, with a pointer.

## Pages

GitLab pages with `page`/`per_page`. The next page is the `X-Next-Page` header (empty on the
last). Keyset pagination (`--pagination keyset`) puts it in a `Link: <…>; rel="next"` header
instead; that URL is followed only when it names the same host and path, and only its query is
taken, so a header cannot send the token somewhere else.

## Configuration

| | |
|---|---|
| `GITLAB_HOST` | `gitlab.example.com` or `https://gitlab.example.com`; no path. `http://` only for this machine |
| `GITLAB_TOKEN` | a personal access token: `read_api` to read, `api` to write. Or name a keyring entry with `GITLAB_KEYRING_SERVICE` and `GITLAB_KEYRING_ACCOUNT` |
| `GITLAB_TOKEN_ENV` | optional name of the environment variable to read instead of `GITLAB_TOKEN` |

**Neither has a default**, and each error names the variable that fixes it: a guessed host
answers "project not found" for a project that exists elsewhere. The token goes in the `PRIVATE-TOKEN` header, is never printed, and is removed from every
error message.

### A project's own values: `.gitlabctl.toml`

At the project root, or wherever `GITLABCTL_CONFIG` points. Defaults for the commands that need
them, and nothing else: **the host and the token are never read from it**, because a file in
whatever repository you stand in must not decide where a token is sent. Every value is also an
option, and the option wins.

```toml
[repos]
groups = ["my-group", "other-group/sub"]
workspace = "~/src/my-group"

[reviews]
ticket_pattern = "[A-Z][A-Z0-9]+-[0-9]+"
```

## `repos`

`GET /groups/:id/projects` with `include_subgroups=true` and `with_shared=false` (GitLab's
default would add projects of other namespaces shared into the group), and `archived=false` unless
`--include-archived`), every page, for each group; a project in two listed groups is one row.
Each row: the full path, name, default branch, archived, the SSH clone URL **as GitLab reports
it** (`ssh_url_to_repo`, never rewritten) and the web URL. With a workspace, `cloned` says
whether a git clone sits directly under it named like the project's path, compared without case
(two projects with the same path in different subgroups both match the one clone).

## `reviews`

GitLab keeps no list of the merge requests you reviewed, so this rebuilds one from your
contribution events (`GET /users/:id/events`, `action=commented` and `action=approved`, every
page): a comment on a merge request, or an approval, counts; a comment on an issue or a commit
does not. Each merge request is then read once (eight at a time, with one client: the token is
read once) and **the ones you authored are left out** (counted in `authored_skipped`). One that
cannot be read (gone, or failing after its retries) is listed in `skipped` with its reason,
and the rest are still answered; when none can be read the command fails. A refused token
(401/403) stops the run with its own exit code rather than reporting nothing. One read waits
at most about four minutes (a 60-second timeout, three attempts, and a `Retry-After` of up to
30 seconds between them) before it is skipped. Each row: project, iid, title, URL, state, the
first and last activity, which actions, and the ticket keys `--ticket-pattern` finds in the
title, the source branch and the description. **There is no default pattern**: without one, no
tickets are extracted. `--since` and `--until` are whole days, both included, **in the GitLab instance's time
zone**, which is how GitLab reads `after` and `before` (each excludes the day it names, so each
is moved one day out). An invalid pattern is reported with where it came from: the option,
the `.gitlabctl.toml` file, or the MCP argument. Events reach back as far as the
instance keeps them.

## MCP: reads only

`gitlabctl mcp` on stdio, or mcp-hub at `/gitlab/mcp` (entry point `agent_plugins.mcp` named
`gitlab`):

| Tool | What it does |
|---|---|
| `gitlab_api_list` | Operations matching some words (`text`), each with `reads`; `writes` (only writes), `limit` (50) |
| `gitlab_api_describe` | One operation (`name`): method, path, `reads`, parameters, body fields |
| `gitlab_api_call` | Run one that reads: `name`, `params` (by the API's names; a list repeats), `paginate` |
| `gitlab_api_request` | A GET by `path` under `/api/v4`, `params` as the query, `paginate` |
| `gitlab_repos` | `repos`: `groups`, `workspace`, `include_archived` |
| `gitlab_reviews` | `reviews`: `since`, `until`, `ticket_pattern` |

An operation that writes is refused before the token is read, whatever is passed, and pointed
to the command line. There is no `--allow-writes` and no `method` argument.

## Not done

- No write has been sent to a real GitLab: writes are tested on a fake transport only.
- `apps/cloudprobe`, `apps/review-monitor` and `plugins/gitlab` still mention, and cloudprobe
  still runs, another GitLab command-line client. They are to be described and, for cloudprobe,
  rebuilt on the REST API.

## Development

```bash
cd apps/gitlabctl
uv sync && uv run pytest                  # 61 offline: fake transport, example.com
uv run pytest -m integration              # 2, need GITLAB_HOST and GITLAB_TOKEN; reads only
uv run ruff check src tests && uv run mypy src
```

## Provenance

The operations come from GitLab's own OpenAPI 3.0 document,
`https://gitlab.com/gitlab-org/gitlab/-/raw/master/doc/api/openapi/openapi_v3.yaml`, which is
generated from the API's definitions (`bin/rake gitlab:openapi:v3:generate`). It is YAML, about
5.6 MB; it is downloaded once, converted to JSON and cached in
`$XDG_CACHE_HOME/gitlabctl/openapi/rest-v4.json` for 30 days (`api spec --refresh` sooner). The
older `openapi_v2.yaml` beside it is marked deprecated by GitLab and is not used.

Measured on 2026-12-09, document `info.version` **19.7** (repository commit `815841ff`): 1 448
paths, **1 973 operations** (883 GET, 3 HEAD, 463 POST, 362 PUT, 29 PATCH, 233 DELETE), every
one with an `operationId`, none duplicated. A sample of 39 well-known endpoints (merge requests
and their notes, discussions, approvals and approval state; projects; groups, their projects and
subgroups; pipelines and their jobs, a job's log; the current user, users, events of a user and
of a project; issues; branches, commits, files and the tree; version; search) was covered 39 of
39. What a newer or older instance has that the document lacks is still reachable with
`api request`.

`repos` and `reviews` were generalised from one project's own scripts: every group, directory
and ticket format they knew became an option or a `.gitlabctl.toml` value.
