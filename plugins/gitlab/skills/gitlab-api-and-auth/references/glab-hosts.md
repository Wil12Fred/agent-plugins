# glab against a self-managed instance

## Logging in

- `glab auth login --hostname gitlab.example.com` — interactive.
- Non-interactive: `--token <t>`, or `--stdin < token-file` (keeps the token out of shell
  history).
- `--api-host host:port` when the API lives elsewhere; `--api-protocol https|http`;
  `--git-protocol ssh|https|http`.
- Tokens go to the system keyring by default; `--insecure-storage` writes plaintext. With
  `GITLAB_CI` or `CI` set, glab uses the config file instead of the keyring.
- glab supports personal access tokens and OAuth.

## Environment

| Variable | Meaning |
|---|---|
| `GITLAB_TOKEN` (also `GITLAB_ACCESS_TOKEN`, `OAUTH_TOKEN`) | token; overrides stored credentials; sent only to the host from `GITLAB_HOST` / `GITLAB_REPO` and hosts already in the config |
| `GITLAB_HOST` | default host (default `gitlab.com`); `GITLAB_URI` then `GL_HOST` are checked after it |
| `GITLAB_API_HOST` | API host if different |
| `GITLAB_REPO` | default repository for `--repo` |
| `NO_PROMPT` / `GLAB_NO_PROMPT` | disable prompts |
| `GLAB_CONFIG_DIR` | config directory (default `~/.config/glab-cli`) |

## Which host is used

- Environment overrides the config file.
- Inside a repository, a git remote on another host beats the `host` config key.
- A host set by environment always wins, and glab errors if no remote matches it.
- Environment variables are not per host: with several instances, use the config file.
- Config files: per user `~/.config/glab-cli/config.yml`; per repository
  `.git/glab-cli/config.yml`; system `/etc/xdg/glab-cli/config.yml`.

## [ours]

- When glab talks to the wrong instance, check in this order: `GITLAB_HOST` and its
  aliases, the repository's remotes, then the config `host`.
- `-R group/project` selects a project explicitly; prefer it in scripts over relying on
  the working directory.

## Sources (read on 2026-12-06)

- https://docs.gitlab.com/cli/
- https://docs.gitlab.com/cli/auth/login/
- https://docs.gitlab.com/cli/configuration/
