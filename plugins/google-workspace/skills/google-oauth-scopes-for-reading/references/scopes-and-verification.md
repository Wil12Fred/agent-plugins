# Scopes, verification and token lifetime: facts

All scopes below are under `https://www.googleapis.com/auth/` except `https://mail.google.com/`.

## Gmail scopes

| Scope | Class | Grants |
|---|---|---|
| `gmail.labels` | non-sensitive | labels only |
| `gmail.send` | sensitive | sending |
| `gmail.readonly` | restricted | read messages and settings |
| `gmail.metadata` | restricted | labels and headers, no bodies |
| `gmail.modify` | restricted | read, compose, send; no permanent delete |
| `gmail.compose`, `gmail.insert`, `gmail.settings.basic` | restricted | drafts, insert, settings |
| `https://mail.google.com/` | restricted | everything, including permanent deletion |

With `gmail.metadata`, `messages.list` cannot take `q`, and `messages.get` cannot use
`format=full` or `format=raw`.

## Drive and Sheets scopes

| Scope | Class |
|---|---|
| `drive.file`, `drive.appdata`, `drive.install` | non-sensitive |
| `drive.apps.readonly` | sensitive |
| `spreadsheets.readonly`, `spreadsheets` | sensitive |
| `drive`, `drive.readonly`, `drive.metadata`, `drive.metadata.readonly`, `drive.activity*`, `drive.meet.readonly`, `drive.scripts` | restricted |

Google recommends `drive.file` with the Picker over restricted Drive scopes where the app
allows it. Restricted Drive scopes are accepted only for certain app categories (backup and
sync, productivity and education, reporting and security).

## Verification

- A restricted scope requires restricted-scope verification; if restricted-scope data is
  stored on or transmitted through servers, also a security assessment.
- Not needed: **Internal** apps (only users of the organisation; no unverified-app screen, no
  100-user cap; an admin may need to approve), **Personal** apps (only the creating account;
  chosen once, cannot be converted), apps in development/testing (the unverified screen and
  the 100-user cap still apply), apps reaching only service-owned data, and apps an admin
  marked trusted or installed from the Marketplace.
- Every app must follow the API Services User Data Policy whether or not it is verified.

## User type and publishing status

- **External**: any Google account. **Internal**: members of the Cloud organisation only;
  others get `org_internal`. **Personal**: the creating account only.
- External apps are **Testing** (up to 100 listed test users) or **In production** (anyone;
  verification may be required).
- Testing: a test user's authorisation, and any refresh token it produced, **expires seven
  days after consent**. Requests for only `openid`, `email`, `profile` are exempt.

## When a refresh token stops working

- The user revokes the app's access.
- Unused for six months.
- The user changes their password and the token carries Gmail scopes.
- More than 100 refresh tokens for one account and one client: the oldest is invalidated
  without warning (service accounts excluded). A larger per-user limit across clients exists.
- Time-based access expired, an admin restricted the service (`admin_policy_enforced`), or a
  Cloud session-length policy ran out.

## Admin controls on app access

- A Workspace admin sets each app to Trusted, Specific Google data, Limited or Blocked.
- A service (Gmail, Drive, …) marked **Restricted** is reachable only by apps set to Trusted or
  Specific Google data. Gmail, Drive, Docs and Chat can also restrict a list of high-risk
  scopes.
- **Trust internal apps** lets the organisation's own internal apps use restricted services.
- Unconfigured third-party apps: by default users may sign in to them; an admin can limit that
  to basic-profile apps or block them all.

## gcloud

- `gcloud auth application-default login`: to add scopes for non-Cloud APIs, create an OAuth
  client and pass it with `--client-id-file`; that client's project is used for quota.
- `gcloud auth login --enable-gdrive-access` is documented as "Enable Google Drive access";
  `--update-adc` also writes the credential to the ADC location, overwriting an earlier
  `application-default login`.
- [ours] Whether the shared gcloud client may obtain a restricted Gmail scope is not documented.
  Observed: it can be refused, while `--enable-gdrive-access` works.

## Token storage

- Never hardcode or commit client credentials; keep them in a secret manager.
- Store user tokens securely at rest (the platform's secure storage: Keychain, Credential
  Locker, Keystore); never transmit them in plain text.
- Revoke tokens when no longer needed, then delete them.
- Ask for the smallest scopes, and only when a feature needs them.

## Sources (read on 2026-12-06)

- <https://developers.google.com/workspace/gmail/api/auth/scopes>
- <https://developers.google.com/workspace/drive/api/guides/api-specific-auth>
- <https://developers.google.com/workspace/sheets/api/scopes>
- <https://developers.google.com/identity/protocols/oauth2>
- <https://developers.google.com/identity/protocols/oauth2/resources/best-practices>
- <https://support.google.com/cloud/answer/13464323>
- <https://support.google.com/cloud/answer/15549945>
- <https://knowledge.workspace.google.com/admin/apps/control-which-apps-access-google-workspace-data>
- <https://docs.cloud.google.com/sdk/gcloud/reference/auth/login>
- <https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/login>
