---
name: gitlab-api-and-auth
description: >
  Use when calling the GitLab REST API or git over HTTPS with a token, or when a call
  to GitLab fails with 401, 403 or 404 — choosing a personal, project or group access
  token and its scopes, putting the token in the right place (PRIVATE-TOKEN or Bearer for
  REST, Basic auth for git), URL-encoding a project path, reacting to a leaked or
  push-blocked token, and pointing glab at a self-managed instance. Do not use for
  reviewing a merge request's content (use gitlab-merge-request-api), for CI/CD pipeline
  YAML, for GitHub, or for how one particular project configured its GitLab — that is the
  project's own documentation.
---

# GitLab: tokens, where they go, and what a failure means

Lines marked **[ours]** are engineering advice, not GitLab's statement. Hosts are
placeholders: `gitlab.example.com`, `group/project`.

## Pick the token

| Need | Token | Note |
|---|---|---|
| Act as yourself, across projects | personal (`glpat-`) | the default prefix is configurable per instance |
| A bot for one project | project access token | creates a bot user; on GitLab.com needs Premium or Ultimate |
| A bot for a group and its projects | group access token | Owner creates it; same tier rule on GitLab.com |
| Read-only scripts | any of the three with `read_api` | `api` is read *and* write |
| Push over HTTPS | `write_repository` | not usable for API calls |

Each defaults to 365 days and expires at midnight UTC. A valid token without the scope
gets **403 `insufficient_scope`**, not 401. Full table: [`references/tokens-and-scopes.md`](references/tokens-and-scopes.md).

## Put it in the right place

- **REST**: header `PRIVATE-TOKEN: <token>` or `Authorization: Bearer <token>`.
- **git over HTTPS**: Basic auth — any **non-blank** username, the token as password.
  OAuth tokens use the username `oauth2`.
- An account with 2FA cannot use its password for git over HTTPS: only a token.

**The trap.** Every token failure on REST is the same `401 Unauthorized` body — missing,
wrong header, expired, revoked. On git it is `HTTP Basic: Access denied`; [ours] both are
often misread as a network or proxy fault. Before debugging the network, call `GET /api/v4/user` with the
same token: 200 means the token is fine and the original call needs other permissions;
401 means the token is bad. A credential helper caching a rotated token produces the same
error; GitLab documents clearing it with `git credential reject`. Detail:
[`references/rest-conventions.md`](references/rest-conventions.md).

## Paths and 404s

- A project is addressed by numeric id or by its **path with `/` encoded as `%2F`**:
  `/api/v4/projects/group%2Fsubgroup%2Fproject`. The same applies to file paths and
  branch names with `/`. Unencoded, the route does not match: 404.
- **404 means "not found or not allowed".** GitLab does not distinguish. [ours] Check
  the token's access before concluding the project is gone.
- Behind a reverse proxy that decodes `%2F`, encoded calls 404 even when correct.

## A token leaked

- **Automatic revocation** of a leaked personal access token happens only when pipeline
  **secret detection** finds it in a **public** project on **Ultimate**. On by default on
  GitLab.com; off on self-managed and Dedicated until an administrator enables it. The
  documented response covers personal access tokens; project and group tokens share the
  prefix but the page does not say they are revoked. [ours] Revoke by hand regardless.
- **Secret push protection** (Ultimate) *blocks* a push containing a secret, in a
  pre-receive hook. It scans diffs only, uses high-confidence patterns, and misses
  tokens with custom prefixes. A skip is recorded in audit events.
- [ours] Treat a token that reached a commit, a log or a ticket as leaked: rotate it
  (the old one stops at once) and check its activity.

Detail and conditions: [`references/leaked-tokens.md`](references/leaked-tokens.md).

## glab on a self-managed host

`glab auth login --hostname gitlab.example.com` (add `--stdin` to read the token from a
file instead of the command line). Non-interactive: `GITLAB_HOST` plus `GITLAB_TOKEN`.
Inside a repository the git remote picks the host; a host set by environment always wins
and glab errors if no remote matches it. Environment variables are not per-host, so
[ours] use the config file when working with two instances. Detail:
[`references/glab-hosts.md`](references/glab-hosts.md).

## References

- [`references/tokens-and-scopes.md`](references/tokens-and-scopes.md) — token types, scopes, lifetime, bot users.
- [`references/rest-conventions.md`](references/rest-conventions.md) — headers, git Basic auth, encoded paths, pagination, status codes.
- [`references/leaked-tokens.md`](references/leaked-tokens.md) — automatic response and secret push protection, per tier and offering.
- [`references/glab-hosts.md`](references/glab-hosts.md) — `glab auth login`, environment variables, host resolution.
