# Pages deployments: facts

## Commands

| Command | Flags worth knowing |
|---|---|
| `wrangler pages project create <name>` | `--production-branch` |
| `wrangler pages deploy [dir]` | `--project-name`, `--branch`, `--commit-hash`, `--commit-message`, `--commit-dirty`, `--skip-caching`, `--no-bundle` |
| `wrangler pages deployment list` | `--project-name`, `--environment`, `--json` |
| `wrangler pages deployment delete <id>` | `--project-name`, `--force` (deletes even with an active alias) |
| `wrangler pages secret put <key>` | `--project-name` |

The latest deployment of a branch cannot be deleted.

Wrangler caches the project name and production branch in `node_modules/.cache/wrangler`.
[ours] A stale cache from another project in the same checkout is a reason to always pass
`--project-name`.

## Direct upload limits

- wrangler: up to 20,000 files, 25 MiB each, one folder (no zip).
- Drag and drop: up to 1,000 files, 25 MiB each, folder or zip.

## Preview deployments

- Pushing a non-production branch (Git integration) or deploying with a non-production
  `--branch` creates a preview. Pull requests from forks do not get one.
- URLs: `<hash>.<project>.pages.dev` (per deployment, kept until it is deleted) and
  `<branch>.<project>.pages.dev` (latest on the branch). A custom domain can be attached to a
  branch alias.
- Previews send `X-Robots-Tag: noindex` by default.
- Git-integrated projects can choose which branches build previews (all, none, or include and
  exclude patterns with `*`; excludes are checked first). Direct upload projects change their
  production branch through the API only.

## CI

- Variables: `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, stored as CI secrets.
- Token: custom, *Account → Cloudflare Pages → Edit*.
- Account id: dashboard, a zone's Overview page, *API* section.
- Wrangler also reads `CLOUDFLARE_API_KEY` with `CLOUDFLARE_EMAIL` (legacy). Deprecated
  names: `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `CF_API_KEY`, `CF_EMAIL`.
- Wrangler's docs suggest a `.env` in the project directory for these values; with `--env`,
  `.env.<name>` is read instead and the two are not merged.

## Variables and secrets

- Dashboard: *Settings → Variables and Secrets*, per production and preview; available at build
  time and to Functions (`context.env`); changes apply on the next deployment.
- Secrets are encrypted and not viewable after saving; set them before the deployment that
  needs them. Do not put secrets in `vars` of the wrangler file.
- Build system variables: `CI=true`, `CF_PAGES=1`, `CF_PAGES_COMMIT_SHA`, `CF_PAGES_BRANCH`,
  `CF_PAGES_URL`.
- Wrangler file: `pages_build_output_dir` is required for the file to be used for deploys. Only
  `production` and `preview` environments exist. Inheritable keys (`name`, `compatibility_date`,
  `compatibility_flags`, `limits`, `placement`, …) can be overridden one by one;
  non-inheritable keys (`vars`, `kv_namespaces`, `d1_databases`, `r2_buckets`, `services`, …)
  must all be restated in an environment that overrides any of them. While the file is in use
  the dashboard cannot edit those fields; deleting it keeps the last deployment's settings.

## Rollbacks and retention

- Target: a successful, undeleted production deployment. Not a preview.
- Dashboard: *Workers & Pages → project → Deployments → ⋯ → Rollback to this deployment*.
- After a rollback you can still move to any newer deployment.
- Retention: deployments older than 30 days are deleted, except the 100 most recent and the
  current production deployment.

## Sources (read on 2026-12-06)

- <https://developers.cloudflare.com/pages/get-started/direct-upload/>
- <https://developers.cloudflare.com/pages/configuration/preview-deployments/>
- <https://developers.cloudflare.com/pages/configuration/branch-build-controls/>
- <https://developers.cloudflare.com/pages/configuration/rollbacks/>
- <https://developers.cloudflare.com/pages/configuration/build-configuration/>
- <https://developers.cloudflare.com/pages/functions/bindings/>
- <https://developers.cloudflare.com/pages/functions/wrangler-configuration/>
- <https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/>
- <https://developers.cloudflare.com/workers/wrangler/commands/pages/>
- <https://developers.cloudflare.com/workers/wrangler/system-environment-variables/>
