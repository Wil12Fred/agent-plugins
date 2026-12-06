# GitLab REST conventions

## Where the token goes

| Channel | How |
|---|---|
| REST, personal / project / group token | `PRIVATE-TOKEN: <token>` (recommended) or `Authorization: Bearer <token>` |
| REST, OAuth token | `Authorization: Bearer <token>` or the `access_token` parameter — **not both** (400) |
| git over HTTPS, access token | Basic auth: any non-blank username, token as password |
| git over HTTPS, OAuth token | username `oauth2`, token as password |

- With 2FA on, the account password does not work for git over HTTPS; use a token with
  `read_repository` / `write_repository`.
- Git for Windows 2.46.0 and later can fail with an **empty** username; set one in the URL
  or remote.
- A credential helper holding an expired, revoked or rotated token gives
  `HTTP Basic: Access denied`. Clear it with
  `printf "protocol=https\nhost=gitlab.example.com\n" | git credential reject`.
- OAuth access tokens are valid for two hours.

## Status codes

| Code | Meaning |
|---|---|
| 400 | missing or invalid attribute |
| 401 | no token, invalid, expired or revoked token — always `{"message": "401 Unauthorized"}` |
| 403 | not allowed; a token without the scope gets `insufficient_scope` |
| 404 | does not exist **or** the caller may not see it |
| 405 | method not supported; non-GET on a moved project |
| 409 | conflicting resource |
| 422 | could not be processed |
| 429 | rate limited; wait `Retry-After` |

**Diagnosing a rejected token:** call `GET /api/v4/user` with it. 200: the token works and
the original call needs other permissions. 401: the token is bad. 403: the token
cannot read the user account.

## Paths

- `/api/v4/projects/:id` takes the numeric id or `NAMESPACE/PROJECT` with every `/` encoded
  as `%2F`: `group%2Fproject`, `group%2Fsub%2Fproject`. The path can differ from the
  displayed name.
- File paths, branch and tag names containing `/` are encoded the same way.
- Unencoded, the request matches no route: 404.
- A reverse proxy that decodes `%2F` before GitLab also produces 404 (GitLab documents
  `AllowEncodedSlashes NoDecode` for Apache).

## Pagination

- **Offset** (default): `page` (1), `per_page` (default 20, max 100). Headers `x-next-page`,
  `x-page`, `x-per-page`, `x-total`, `x-total-pages`, and `Link`. Follow `Link` rather than
  building URLs.
- Over 10,000 records, `x-total`, `x-total-pages` and `rel="last"` are omitted.
- **Keyset** (selected endpoints): `pagination=keyset` with `order_by` and `sort`; follow
  `Link rel="next"`; no `Link` means the end.

## [ours]

- Loop until `x-next-page` is empty, never until `x-total`: it can be absent.
- Do not print or log the `PRIVATE-TOKEN` header when tracing a request.

## Sources (read on 2026-12-06)

- https://docs.gitlab.com/api/rest/authentication/
- https://docs.gitlab.com/api/rest/
- https://docs.gitlab.com/api/rest/troubleshooting/
- https://docs.gitlab.com/api/oauth2/
- https://docs.gitlab.com/user/profile/personal_access_tokens/
- https://docs.gitlab.com/topics/git/troubleshooting_git/
- https://docs.gitlab.com/user/profile/account/two_factor_authentication_troubleshooting/
