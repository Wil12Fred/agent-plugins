---
name: cloudflare-pages-deploys
description: >
  Use when deploying a static site or Pages Functions to Cloudflare Pages with wrangler, or
  debugging such a deploy — a deploy that went to production instead of preview (or the
  reverse), a preview URL that does not match the branch, a custom domain that did not change,
  a project that does not exist, CI authentication, variables that differ between production
  and preview, or a rollback. Do not use for Workers deployments (separate rollback and
  versioning system), for DNS or WAF in front of the site, or for how one project names its
  branches.
---

# Cloudflare Pages deploys

Lines marked **[ours]** are engineering advice, not Cloudflare's statement.

## Which environment a deploy lands in

The **branch** decides it, not the command. A deployment on the project's **production
branch** updates `<project>.pages.dev` and every custom domain; any other branch makes a
**preview** that touches neither.

```sh
npx wrangler pages deploy dist --project-name=my-site --branch=main        # production, if main is the production branch
npx wrangler pages deploy dist --project-name=my-site --branch=feature-x   # preview
```

- Without `--branch`, wrangler takes the branch from the Git workspace it runs in. [ours] In CI
  (detached HEAD, a tag build) always pass `--branch`, so the environment is not an accident.
- A preview gets two URLs: `<hash>.<project>.pages.dev`, fixed to that deployment, and
  `<branch>.<project>.pages.dev`, moving to the branch's latest deploy. The branch is
  lower-cased and non-alphanumerics become `-`: `fix/api` → `fix-api`. [ours] Link the hash URL
  in a review; the alias moves under the reviewer.
- Previews are **public** by default; an Access policy in the project settings can restrict
  them, and it does not cover production or custom domains.

## The project

- **Direct upload and Git integration are chosen at creation and cannot be swapped.** A direct
  upload project never becomes Git-connected; that needs a new project.
- A direct upload project has no production-branch control in the dashboard: set it at
  creation (`wrangler pages project create my-site --production-branch=main`) or later through
  the API (`production_branch`).
- `wrangler pages deploy` can offer to create a missing project. [ours] Create it once, by hand,
  with an explicit production branch; a CI job cannot answer a prompt, and a guessed production
  branch makes every later deploy land in the wrong environment.

## Credentials

CI needs `CLOUDFLARE_API_TOKEN` (custom token, *Account → Cloudflare Pages → Edit*) and
`CLOUDFLARE_ACCOUNT_ID`. The old `CF_*` names are deprecated.

[ours] **Do not export the app's whole `.env` into the shell that runs wrangler.** Pass the two
variables alone (`CLOUDFLARE_API_TOKEN=… CLOUDFLARE_ACCOUNT_ID=… npx wrangler pages deploy …`).
An app `.env` holds unrelated secrets and may hold a different account's `CLOUDFLARE_*`, and
whatever the shell exports, wrangler and every build step see.

## Variables per environment

Production and preview are the only two environments. Variables set in the dashboard are
per environment and reach both the build and Functions, **from the next deployment**. If the
project has a wrangler file with `pages_build_output_dir`, that file is the source of truth and
the dashboard fields become read-only; `env.preview` / `env.production` override it, but an
override of one non-inheritable key (`vars`, bindings) must restate all of them. Details:
[`references/deploys.md`](references/deploys.md).

## Rollback

Only to a **production** deployment that built successfully and still exists. A preview is not
a target. Deployments older than 30 days are deleted, except the 100 newest and the live one.
[ours] Rolling back does not fix the branch: the next push to it deploys again.

Commands, flags, limits and retention with their sources:
[`references/deploys.md`](references/deploys.md).
