# Desktop (installed-app) OAuth flow: facts

Further reading (not a step), through any `books` server: book `web-back-end`, section `13.2.3` (OAuth 2.0 for native and desktop apps: loopback redirects, PKCE, refresh tokens).

## Client

- Credentials → OAuth client ID → application type **Desktop app**.
- A desktop app is a public client: it cannot keep a secret. The client id, and sometimes a
  secret, ship with the app; `client_secret` is optional in the code exchange and in refresh.

## Endpoints

- Authorization: `https://accounts.google.com/o/oauth2/v2/auth`
- Token: `https://oauth2.googleapis.com/token`

## Redirect

- Loopback: `http://127.0.0.1:<port>` or `http://[::1]:<port>`, the app listening on a free
  port. `localhost` works but can trip local firewalls. Recommended for macOS, Linux and
  Windows desktop apps.
- Custom URI schemes are no longer supported (impersonation risk).
- The manual copy/paste (out-of-band) flow is no longer supported; an OOB `redirect_uri`
  produces `redirect_uri_mismatch`.

## Authorization request

- `client_id`, `redirect_uri`, `response_type=code`, `scope` (space-separated).
- PKCE always: `code_challenge` with `code_challenge_method=S256` (recommended) or `plain`;
  the verifier is 43–128 unreserved characters.
- Incremental authorization is not supported for installed apps.
- Refresh without the user present requires having requested offline access.
- `prompt=consent` forces the consent screen; Google documents it as the way to obtain a new
  refresh token when the user already granted one.

## Code exchange and refresh

- Exchange: POST to the token endpoint with `code`, `client_id`, optional `client_secret`,
  `redirect_uri`, `grant_type=authorization_code`, `code_verifier`.
- Refresh: POST with `client_id`, optional `client_secret`, `grant_type=refresh_token`,
  `refresh_token`. Installed apps are always given a refresh token.
- Issuance limits per client and user apply; past them older refresh tokens stop working.

## [ours] What gpull does with it

- `gpull auth consent --client-secret <file>` reads the downloaded client JSON, opens the
  browser on a `127.0.0.1` loopback port, asks for `gmail.readonly` with
  `access_type=offline&prompt=consent`, and stores client id, secret and refresh token as one
  entry in the OS keyring (Secret Service via `secret-tool`).
- `gpull auth status` reports, without printing secrets, whether that entry exists and whether
  the gcloud login carries a Drive scope.
- `gpull auth token` is the only command that prints a token, for piping into `curl`.

## Sources (read on 2026-12-06)

- <https://developers.google.com/identity/protocols/oauth2/native-app>
- <https://developers.google.com/identity/protocols/oauth2>
