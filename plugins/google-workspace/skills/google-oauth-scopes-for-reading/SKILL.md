---
name: google-oauth-scopes-for-reading
description: >
  Use when choosing or debugging the OAuth scope and client for reading Gmail, Drive or Sheets
  data from a script or CLI — which scope is sensitive and which restricted, whether the app
  needs Google verification, a refresh token that dies after seven days, an "access blocked"
  or admin_policy_enforced error, setting up a Desktop OAuth client with a loopback redirect,
  or where to keep the token. Do not use for service accounts and domain-wide delegation, for
  writing or sending through the APIs, for signing users into a web app, or for which account
  or project one organisation uses.
---

# OAuth scopes and clients for reading Workspace data

Lines marked **[ours]** are engineering advice, not Google's statement.

## Classify the scope before you design the auth

Google sorts scopes into non-sensitive, sensitive and restricted, and the class decides the
verification path. The ones a reader meets:

| Need | Narrowest scope | Class |
|---|---|---|
| Message bodies and attachments | `gmail.readonly` | restricted |
| Headers and labels only | `gmail.metadata` | restricted (and no `q` search, no `format=full`) |
| Cell values of a Sheet | `spreadsheets.readonly` | sensitive |
| Any Drive file's bytes or an export | `drive.readonly` | restricted |
| Only files the user opened with the app or picked | `drive.file` | non-sensitive |

- **Every Gmail read scope is restricted**, `gmail.metadata` included. There is no
  sensitive way to read mail.
- **`drive.readonly` is restricted** in both the Drive and the Sheets scope tables, and so is
  `drive.metadata.readonly`. A tool or page that calls it sensitive is out of date; trust
  Google's table. If all you need is a Sheet's values, `spreadsheets.readonly` (sensitive) is the
  lighter scope.
- Restricted scopes need restricted-scope verification for a public app, and a security
  assessment if the data is stored on or passes through a server.

## You usually do not need verification

Verification is not needed when the app is **Internal** (only users of your Workspace or Cloud
Identity organisation; no unverified screen, no 100-user cap, though an admin may have to
approve it), **Personal** (only the creating account; a one-time choice that cannot be changed
later), or in development with fewer than 100 users who click through the unverified-app
warning.

[ours] For a CLI reading your own organisation's mail or files, an Internal consent screen on
a project in that organisation is the shortest legitimate path. That is what `gpull auth
consent` expects.

## The seven-day trap

An **External** app in **Testing** status gets refresh tokens that **expire seven days after
consent**, unless it asks only for `openid`/`email`/`profile`. A script that "stops working
every week" is this. Internal and Personal apps are not affected; publishing an External app
is the other way out, and it then needs verification for these scopes.

Other ways a refresh token dies: the user revokes it, six months unused, a password change
(only when it carries Gmail scopes), more than 100 refresh tokens for one account and client
(the oldest is dropped silently), or an admin policy. Details:
[`references/scopes-and-verification.md`](references/scopes-and-verification.md).

## The client: Desktop app, loopback, PKCE

- Create an OAuth client of type **Desktop app**. Its secret is not confidential; Google says
  so, and `client_secret` is optional in the token exchanges.
- Redirect to `http://127.0.0.1:<port>` (or `[::1]`), listening on the port. The copy-paste
  out-of-band flow and custom URI schemes are no longer supported.
- Use PKCE (`S256`). Incremental authorization is not supported for installed apps: ask for
  the scopes together.
- [ours] Ask for offline access and force the consent screen the first time, or a second
  authorisation may return no refresh token. `gpull` sends `access_type=offline` and
  `prompt=consent` for this reason.

Endpoints, parameters and the refresh request:
[`references/desktop-oauth-flow.md`](references/desktop-oauth-flow.md).

## Why the shared gcloud login is not enough

`gcloud auth application-default login` documents that scopes outside Google Cloud need **your
own client** (`--client-id-file`). `gcloud auth login --enable-gdrive-access` is documented
only as "Enable Google Drive access".

[ours] Observed, not documented: Google can refuse the shared gcloud client a restricted Gmail
scope ("access blocked"), while the Drive flag works. The documented mechanism that produces
such a block is a Workspace admin marking Gmail or Drive as a *restricted service*: then only
apps set to Trusted or Specific Google data may use it, and "Trust internal apps" lets the
organisation's own Internal clients through. So: Drive through gcloud may work, Gmail needs an
Internal Desktop client of your own. `gpull auth status` reports which case you are in.

[ours] Observed: a scope cannot be added afterwards from the command line. `gcloud auth print-access-token
--scopes=...` only narrows to scopes the login already holds; asking for one it lacks fails with
"Invalid scopes value". Adding one takes a browser consent once (for Drive, `gcloud auth login
--enable-gdrive-access`), and then tokens carry it.

## Keep tokens out of files

Google's guidance: never commit client credentials, store user tokens securely at rest using
the platform's secure storage, and revoke and delete them when no longer needed. Request the
smallest scopes.

[ours] On a workstation, the OS keyring (Secret Service, Keychain, Credential Locker) is that
storage; a `token.json` next to the script is not. `gpull` keeps the refresh token in the
keyring and prints an access token only from `gpull auth token`, for piping. Never pass a
token as a command-line flag: it lands in shell history and the process list.

Facts with their sources:
[`references/scopes-and-verification.md`](references/scopes-and-verification.md),
[`references/desktop-oauth-flow.md`](references/desktop-oauth-flow.md).

## Further reading

Book `web-back-end`, sections `13` (OAuth 2.0) and `13.2.3` (native and desktop apps), through any `books` server. Not needed to follow this skill.
