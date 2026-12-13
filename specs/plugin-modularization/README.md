# Splitting the plugins by where they are switched on

Status: **implemented** (#21 to #25): every plugin below exists with its first skills. The table
is the plan as written on 2026-12-06; `plugins/` is what exists. Not built, and added only when
a project needs them: more payment sandbox drivers, a partner-API client and other booking
aggregators, receipts for other countries, GA4, Sentry symbol upload, a Play Developer API
client and commands for browser automation.

## The rule

A plugin is the unit a project switches on. So the boundary between two plugins is
**where they are activated**, not how many skills they hold: a skill only costs its
description until it is used, and a plugin that bundles topics used in different
repositories forces every repository to carry all of them.

Two consequences:

- Do not split finer than activation. Two skills always used in the same projects
  belong in the same plugin.
- A plugin carries no project's knowledge. Each skill is written from the vendor's
  or the project's **public** documentation; how one organisation wires a technology
  stays in that organisation's own repository, which points at the skill here.

## The plugins

✅ exists · ⏳ to write

| Plugin | Skills | Command / MCP | Switched on in |
|---|---|---|---|
| **agent-toolkit** | ✅ verifying-a-claim, measuring-technical-debt, design-patterns, closing-a-review-loop, authoring-skills-and-subagents, vetting-third-party-tooling, verified-state-contract, integration-patterns | `agentctl` | every project |
| **sdlc** (new) | ⏳ reviewing-a-merge-request, adapting-spec-driven-development, intaking-a-ticket, reconstructing-an-incident, an ISO/IEC 25010 and 25012 quality-model reference | — | projects with tickets and merge requests |
| **workstation** | ✅ the five Arch Linux skills | — | this kind of machine only |
| **payments** (from `integrations`) | ✅ stripe-connect-money-flow, mercadopago-bricks, transbank-oneclick-mall · ⏳ sandbox drivers | `transbank-sandbox` | projects that take payments |
| **booking-partners** (from `integrations`) | ✅ totalpass-partner-api · ⏳ other aggregators, only where their documentation is public | ⏳ a partner-API client | booking projects |
| **e-invoicing** (from `integrations`) | ✅ peru-electronic-receipts · ⏳ other countries | — | projects that issue receipts |
| **web-analytics** (from `integrations`) | ✅ meta-pixel-events · ⏳ GA4 | — | web front-ends |
| **datastores** | ⏳ gating-a-sql-query (MySQL `sql_mode`, online DDL, EXPLAIN, sargability), redis-work-queues, zeromq-request-reply | — | back-ends |
| **cloud-ops** | ⏳ gke-scheduling-and-autoscaling, gke-ingress-and-gclb, cloud-logging-queries, helm-render-verification, aws-static-frontends | `cloudprobe` | infrastructure repositories, incident work |
| **cloudflare** | ⏳ cloudflare-pages-deploys, cloudflare-edge (DNS, Log Explorer, Authenticated Origin Pulls, Tunnel) | `cloudprobe cloudflare` | sites on Pages, infrastructure |
| **mobile-release** | ⏳ App Store Connect, TestFlight and Fastlane, Google Play, Firebase APNs, Sentry symbol upload, a pinned Flutter toolchain | ⏳ a Play Developer API client | app repositories |
| **browser-automation** | ⏳ DevTools-protocol primitives, measuring a page, a CAPTCHA refusal is *blocked* and never pass or fail | ⏳ | projects with browser end-to-end checks |
| **jira** | ⏳ ADF and comment techniques | `jiractl` | projects tracked in JIRA |
| **gitlab** | ⏳ gitlab-api-and-auth (REST token header vs git-over-HTTPS Basic auth, secret detection revoking a pushed token) | — | projects hosted on GitLab |
| **google-workspace** | ⏳ reading Gmail attachments, Drive and Sheets | `gpull` | where those sources are read |

## Not plugins

`agent-sessions`, `slack-bridge`, `claude-sessions`, `codex-sessions`, `terminals`
and `mcp-hub` are services of the machine — systemd units and CLIs. They are not
switched on per project.

## Changes to what exists

- `integrations` splits into **payments**, **booking-partners**, **e-invoicing**
  and **web-analytics**: its six skills are used in different repositories.
- `agent-toolkit` stays as it is. The delivery skills go to **sdlc**: the toolkit
  is method for any repository; sdlc assumes tickets and merge requests.

## Limit

Codex installs plugins per user only (see `../claude-codex-plugin-support/`), so in
Codex every installed plugin is active everywhere. The split pays off per project in
Claude Code; in Codex, per project, the same files are shipped as project files.
