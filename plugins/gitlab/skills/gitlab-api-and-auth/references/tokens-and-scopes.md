# GitLab access tokens and scopes

## Types

- **Personal access token.** Acts as the user. Prefix `glpat-` by default; an instance can
  configure the personal-token prefix, and no other prefix is configurable.
- **Project access token.** Limited to one project; cannot reach other projects or create
  tokens. Creating it creates a **bot user** (`project_{id}_bot_{random}`) with the role and
  scopes chosen; its work is attributed to the bot. Needs Maintainer or Owner.
  GitLab.com: Premium or Ultimate (trials: one token). Self-managed and Dedicated: any licence.
- **Group access token.** A bot member of the group, inheriting into subgroups and
  projects. Needs Owner. Same GitLab.com tier rule; not available during a trial there.
- Project and group tokens also start with `glpat-`.
- **Deploy tokens** (`gldt-`) and deploy keys reach repositories and registries but
  **not the REST API**. Job tokens reach only certain endpoints.

## Scopes (personal / group / project)

| Scope | Gives | Not on |
|---|---|---|
| `api` | full read and write API, registries included; covers git read and write | |
| `read_api` | read-only API | |
| `read_repository` | clone, fetch, pull over HTTPS | |
| `write_repository` | pull and push over HTTPS; **not usable for API authentication** | |
| `read_registry` / `write_registry` | container registry pull / push (group and project tokens need both to push) | |
| `create_runner` / `manage_runner` | runners | |
| `self_rotate` | rotate this token only | |
| `read_user` | own profile and read-only `/users` | group, project |
| `sudo`, `admin_mode`, `read_service_ping` | administrator actions | group, project |

A valid token that lacks the scope gets `403` with `insufficient_scope`.

## Lifetime

- Defaults to 365 days; expires at **midnight UTC** on the date. Default maximum 365 days;
  administrators can change it from GitLab 17.6.
- Expiry emails 7 days before, and 30 and 60 days before from 17.6.
- **Rotate** creates a replacement with the same scopes; the old token stops at once.
  **Revoke** is immediate and final.
- A project or group bot user is deleted 30 days after its last token is revoked or expires.

## [ours]

- Prefer `read_api` for anything that only reads; a review bot that approves needs `api`.
- A project token is the narrowest blast radius when the tier allows it.
- Keep tokens out of clone URLs: GitLab notes such a URL lands in shell history and `.git/config`.

## Sources (read on 2026-12-06)

- https://docs.gitlab.com/user/profile/personal_access_tokens/
- https://docs.gitlab.com/user/project/settings/project_access_tokens/
- https://docs.gitlab.com/user/group/settings/group_access_tokens/
- https://docs.gitlab.com/security/tokens/access_token_scopes/
- https://docs.gitlab.com/security/tokens/
