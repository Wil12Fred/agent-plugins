# gitlabctl

Status: **in review** (PR #42, branch `feat/gitlabctl`). Updated 2026-12-09.

## Goal

The whole GitLab REST API v4 from the terminal, shaped like `jiractl` and `slackctl`: every
operation of GitLab's published OpenAPI document by its own name, anything else by method and
path, pages joined, writes guarded; plus two commands a project needs every week (`repos`,
`reviews`) and a read-only MCP server. Package: `apps/gitlabctl`.

## Decisions

- **The REST API only.** gitlabctl speaks HTTP to `/api/v4` and leans on no other GitLab
  client, and its documentation names none.
- **Two layers.** A native one (`api list/describe/call/request/spec`, and each operation
  callable top-level by name) built on `opscore.apigateway`; and custom commands `repos` and
  `reviews`, which win a name over an operation.
- **The description:** GitLab's own `doc/api/openapi/openapi_v3.yaml` (generated from the API's
  definitions), YAML converted once to JSON and cached under `$XDG_CACHE_HOME/gitlabctl/openapi`.
  Measured: version 19.7, 1973 operations, a 39-endpoint sample covered 39/39. What it lacks
  stays reachable with `api request`. The deprecated `openapi_v2.yaml` is not used.
- **Reads and writes by HTTP method.** GET and HEAD read; POST, PUT, PATCH, DELETE write and
  need `--confirm-prod-write` (`--dry-run` prints the request). A write is never repeated.
- **Configuration:** `GITLAB_HOST` and `GITLAB_TOKEN` are required, with no defaults; a missing
  one is a `ConfigError` naming it. The token is the `PRIVATE-TOKEN` header, never printed,
  scrubbed from errors. `.gitlabctl.toml` holds groups, workspace and ticket pattern, never the
  host or the token.
- **Raw paths stay under `/api/v4`:** no host, no `.`/`..` segment (decoded), no `?`, `#`,
  backslash or control character. Path parameters are decoded once (strictly) and encoded once.
- **Pages:** `X-Next-Page`, or a keyset `Link rel="next"` only on the same host and path.
- **MCP:** reads only, no `--allow-writes`; mcp-hub entry point `gitlab`.
- **`reviews`:** rebuilt from the user's `commented`/`approved` events, own merge requests left
  out; no default ticket pattern. A merge request that is gone or failing is skipped with its
  reason; a refused token stops the run; all skipped is a failure.

## Status

Done (branch `feat/gitlabctl`, all signed):

| Commit | What |
|---|---|
| `ddf8eb8` | opscore: `Rest.exchange`, response headers |
| `07144dc` | gitlabctl: the package, wiring, README, tests |
| `11f6941` | apigateway: an encoded path value is not encoded twice; encoded dot segments refused |
| `f1de09d` | rest: a repeated read waits `Retry-After`, bounded |
| `0dde670` | gitlabctl: `with_shared=false`; reviews skip one failure; one client per command; regex source named; no other client named |
| `5eacc17` | a refused token stops reviews; all-skipped fails; ASCII-only `Retry-After`; strict UTF-8 path escapes |

Tests: gitlabctl 61 + 2 integration, opscore 242. `make check` and `make namegate` green. A live
read-only check (GET only) of `api request GET /user`, an operation with `--paginate`, `repos`
and `reviews` passed; nothing from it is in the repository.

In progress: the review round on PR #42 (two rounds addressed so far).

Remains:

1. Close the review round on PR #42; it is merged by its owner, not by an agent.
2. A separate PR: remove the remaining mentions of the other GitLab command-line client from
   `apps/cloudprobe` (which still runs it), `plugins/gitlab` (skills, manifests, the
   marketplace entry) and `apps/review-monitor` (README, `sources.py`), describing each on the
   REST API's terms.

Known limits: multipart operations (uploads) and binary answers are refused; no write was sent to
a real GitLab; `repos` matches clones one level under the workspace; one merge request read
waits at most about four minutes.
