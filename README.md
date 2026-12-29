# agent-plugins

Tooling for coding agents: a **CLI**, an **MCP server**, **skills**, three
**subagents**, and a **Slack bridge** that lets you drive Claude Code and Codex
sessions from a phone. Everything here is project-agnostic — no company, no
product, no host names, no ticket numbers.

```
tools/vscode-terminal-bridge/   a VS Code extension: type into one *specific* terminal
tools/namegate.py               the name-leak and secret-shape gate, stdlib only
tools/skillcheck.py             both vendors' plugin rules; skills route, link and cite

plugins/agent-toolkit/     Claude Code and Codex (Codex: skills and MCP, not the subagents or hook)
├── src/agentctl/          the CLI and the MCP server
├── skills/                11 skills — SKILL.md, so Claude Code, Codex, Gemini and Cursor all read them
├── agents/                3 subagents — Claude Code only
├── hooks/                 a SessionStart hook: injects the project's agent registry, if it has one
├── examples/              an agent registry for a fictitious project
└── tests/                 288 tests

plugins/workstation/       Claude Code and Codex
└── skills/                5 skills — Arch machines' own operations (KDE and XFCE)

plugins/payments/          Claude Code and Codex: 3 skills — payment gateways, from public docs, dated
plugins/booking-partners/  Claude Code and Codex: 1 skill — a booking aggregator's partner API
plugins/e-invoicing/       Claude Code and Codex: 1 skill — electronic receipts, from public rules
plugins/web-analytics/     Claude Code and Codex: 1 skill — web tracking events
plugins/agent-sessions/    Claude Code and Codex: 2 skills — a dispatched item; talking to other sessions
plugins/slack-bridge/      Claude Code and Codex: 1 skill — for a session working a handed-over Slack thread
plugins/sdlc/              Claude Code and Codex: 15 skills — Delivery method (SDLC): spec-driven commands, tickets, reviews
plugins/google-workspace/  Claude Code and Codex: 3 skills — Google Workspace, from public docs
plugins/browser-automation/ Claude Code and Codex: 3 skills — Browser automation, from public docs
plugins/ui-review/         Claude Code and Codex: 2 skills, and a reviewer and a designer agent for Claude Code — Interface review and design, from public docs and the course books
plugins/mobile-release/    Claude Code and Codex: 5 skills — Mobile release, from public docs
plugins/jira/              Claude Code and Codex: 2 skills — JIRA Cloud API, from public docs
plugins/gitlab/            Claude Code and Codex: 2 skills — GitLab API, from public docs
plugins/cloud-ops/         Claude Code and Codex: 6 skills — Cloud operations, from public docs
plugins/datastores/        Claude Code and Codex: 4 skills — Datastores and messaging, from public docs
plugins/cloudflare/        Claude Code and Codex: 3 skills — Cloudflare, from public docs

ui/                        what people see, in TypeScript (`ui/README.md`)
├── sessions/              the Sessions app, Android and web: every session in one list, read and written to
└── chat-ui/               the parts of a chat any app can use
workers/chat/              the session behind a chat that only talks
workers/ui-ux/             a front end's UI/UX agent, one session per front end (ui-review's method)

apps/                      services and CLIs, sharing `opscore`
├── opscore/               errors, output, secrets, env, guard, http, sql guard
├── ARCHITECTURE.md        the session stack: products joined by entry points
├── terminals/             type into the tmux, Konsole or VS Code terminal hosting a process
├── claude-sessions/       find, drive and supervise Claude Code sessions (engine and worker plugin)
├── codex-sessions/        find, drive and supervise Codex sessions (engine and worker plugin)
├── agent-sessions/        the session manager: channels, engines and workers joined by routes, a queue and a ledger
├── slack-bridge/          Slack as a channel of the session manager, and the `slack-bridge` command
├── slack-app/             what people see there: buttons, windows, Home
├── mcp-hub/               one local HTTP service for every installed MCP server, each at /<name>/mcp
├── cloudprobe/            GKE + Cloudflare forensics, and a deploy watcher
├── gpull/                 read-only Gmail attachments and Drive/Sheets exports
├── review-monitor/        watch a GitLab review asked for in Slack, yours to do or to get
├── jiractl/               JIRA Cloud: every REST operation by name, markdown → ADF, and an MCP server
├── slackctl/              the Slack Web API: every method by name, pages followed, writes guarded
├── gitlabctl/             the GitLab REST API v4: every operation by name, repos and reviews, a read-only MCP server
├── totalpass/             TotalPass partner API client: confirmed writes, staging by default
├── transbank-sandbox/     Transbank integration environment: Oneclick Mall, Webpay Plus, test cards
├── mercadopago-sandbox/   Mercado Pago test cards, webhook signatures, test payment lookup and refund
├── model-gateway/         a local model gateway: contract-v1 API for applications, the coding agent's frontend
├── anthropic-models/ ollama-models/ openai-models/  its backends (and the messages <-> responses translator)
├── gateway-chat/          an engine for keyed sessions: no memory; each turn one gateway /v1/chat
├── app-channel/           an application's end users as keyed sessions, served over HTTP
├── bookkit/               Markdown books as structured sources: check, EPUB, JSON bundle, audiobook, agent skills, scaffolding, MCP
├── mathspeech/            a formula said in words (O(n): "big O of n"), English and Spanish, standard library only
├── sessions-api/          what a phone may ask of the session manager, over HTTP; the server of ui/sessions
├── chat-files/            what is attached to a chat's message: kept, prepared, put in words for a model
├── notifiers/             where a short message to a person goes: KDE Connect, any command, nowhere
├── session-alerts/        tells a person, once, that a session waits for them
├── device-watch/          the physical device an agent needs: adb state, asking its owner, one-app screenshots
├── otp/                   one-time codes (TOTP) from accounts in the OS keyring, an authenticator's export imported
├── plan-limits/           how much of each plan limit Claude Code and Codex used, each window a sensor
├── codemap/               a JS/TS app's service map and flows, read offline from its source: JSON, Mermaid, figures, e2e cases
├── warden/                one machine's shared services, checkouts and heavy jobs between sessions: leases, restarts in step, a fair queue
└── tests/                 what reads the whole stack as text (`make layers`): no package of its own
```

| Package | Tests |
|---|---|
| `plugins/agent-toolkit` | 341 |
| `apps/slack-app` | 39 |
| `apps/slack-bridge` | 265 unit + 26 integration (parity with the code before the split, standalone, e2e) |
| `apps/agent-sessions` | 565 + 3 integration |
| `apps/claude-sessions` | 505 + 7 integration |
| `apps/codex-sessions` | 252 + 4 integration |
| `apps/terminals` | 55 + 3 integration |
| `apps/tests` (`make layers`) | 123 |
| `apps/mcp-hub` | 31 + 1 integration |
| `apps/cloudprobe` | 86 |
| `apps/opscore` | 290 |
| `apps/gpull` | 10 |
| `apps/totalpass` | 102 + 4 integration |
| `apps/transbank-sandbox` | 72 + 4 integration |
| `apps/mercadopago-sandbox` | 69 + 5 integration |
| `apps/jiractl` | 80 + 4 integration |
| `apps/slackctl` | 88 |
| `apps/gitlabctl` | 61 + 2 integration |
| `apps/review-monitor` | 66 |
| `apps/device-watch` | 56 + 2 integration |
| `apps/notifiers` | 7 |
| `apps/session-alerts` | 9 |
| `apps/sessions-api` | 67 |
| `apps/chat-files` | 16 |
| `apps/otp` | 23 |
| `apps/plan-limits` | 5 |
| `apps/mathspeech` | 117 |
| `apps/codemap` | 46 |
| `apps/warden` | 82 |
| `ui` (`make ui-check`) | 480 |

---

## The CLI

`agentctl` answers questions about a repository by reading it, and does a few jobs an agent
otherwise improvises. Every command takes `--json`.

```bash
uvx --from plugins/agent-toolkit agentctl detect .      # which practices this repository adopted
uvx --from plugins/agent-toolkit agentctl rules .       # which rules it declared for itself
uvx --from plugins/agent-toolkit agentctl portable .    # which code is not about this project
uvx --from plugins/agent-toolkit agentctl strays .      # which executables sit outside the code
```

Those four are also its MCP server, read-only. The rest (`registry`, `clipboard`, `android`,
`dev pdf|pptx|css|mermaid`, `drive`), and why each one works as it does:
[`agentctl`](plugins/agent-toolkit/docs/agentctl.md).

---

## The services

The main CLIs under `apps/`, sharing `opscore` — one error taxonomy, one JSON
envelope, one write guard, written once.

**[`cloudprobe`](apps/cloudprobe)** — read-only forensics for a GKE + Cloudflare
deployment: probe failures, logs, metrics, edge requests, the topology diagram,
and a watcher that answers *did the thing I just shipped make anything worse*.
Nothing has a default cluster or zone, on purpose: a wrong cluster does not
produce an error, it produces an answer.

**[`gpull`](apps/gpull)** — the two Google things the APIs make awkward:
exporting a private Sheet and downloading a Gmail attachment's bytes.

**[`jiractl`](apps/jiractl)** — JIRA Cloud, with the part that is actually hard:
its comment API takes **ADF**, a nested document tree, not text. Write markdown,
get headings, tables, code blocks and resolved `@mentions`. It also does the
obscure one — embedding an attachment *inside* a comment needs a media id that
is not in the upload response. `jiractl mcp` serves it to an agent, read-only by default, every operation included.
And **every other REST operation by its own name**, from Atlassian's published OpenAPI
documents (platform v3/v2, Software, Service Management): `jiractl add-comment
--issueIdOrKey PROJ-1 --input body.json --confirm-prod-write`, `jiractl api describe edit-issue`.

**[`slackctl`](apps/slackctl)** — the whole Slack Web API: `slackctl chat.update --channel C1
--ts 1712.0001 --text … --confirm-prod-write`, any method by name (even one Slack's old
description lacks), cursor pages joined with `--paginate`, file uploads in Slack's three calls. Several apps, each with
its own tokens (`--app`), and the weekly jobs in one command: `thread`, `download`, `find-user`,
`find-channel`, `dm`, `purge`.
`slackctl mcp` (and mcp-hub at `/slack-api/mcp`) offers the reading methods to an agent;
writes stay with the channel's tools and the terminal.

**[`gitlabctl`](apps/gitlabctl)** — the whole GitLab REST API v4: all 1973 operations of
GitLab's published OpenAPI document by name (`gitlabctl get-api-v4-projects-id-merge-requests
--id group/project --paginate`), anything else by `api request GET /path`, pages joined from
`X-Next-Page` or a keyset `Link`, every write behind `--confirm-prod-write`. Plus `repos` (a
group's projects and which are cloned locally) and `reviews` (the merge requests you reviewed,
rebuilt from your events). `gitlabctl mcp` (mcp-hub at `/gitlab/mcp`) offers the reads only.
All three run on `opscore.apigateway`, which turns any OpenAPI document into commands.

## The Slack bridge

[`apps/slack-bridge`](apps/slack-bridge) is a service rather than a plugin: a
Socket Mode listener that lets you drive Claude Code and Codex sessions from a
private Slack channel. Reply in a thread, the agent answers in that thread, and
the session survives — so you can pick one up from your phone. It is one channel
of [`agent-sessions`](apps/agent-sessions); the engines are plugins of their own.

```bash
uvx --from 'apps/slack-bridge[agents,app]' slack-bridge health
```

Everything is environment-driven; the tokens, the channel, the allowlist and the
agent binaries are all variables. It needs `tmux` and, on KDE, `qdbus` — which no
variable fixes, so [its README](apps/slack-bridge/README.md) says so up front.

The command used to be `slackbridge`: see
[upgrading](apps/slack-bridge/README.md#upgrading-to-the-slack-bridge-name).

---

## The skills

`SKILL.md` is a cross-vendor standard, so these run unmodified on Claude Code,
Codex CLI, Gemini CLI and Cursor.

| | |
|---|---|
| `verifying-a-claim` | fourteen ways a check passes while proving nothing, and the questions to answer before writing "verified", "blocked" or "ready" |
| `proving-a-test` | defining a case with its controls, breaking the rule on purpose to see the test fail, a verdict and a cause for each, and the evidence to leave; crash and load tests, and comparing a migrated system with the old one |
| `authoring-skills-and-subagents` | command vs skill vs subagent; a `description` that routes; declaring guarantees instead of requesting them |
| `vetting-third-party-tooling` | never install a third-party MCP — clone, read, score 1-10, adapt or escalate |
| `verified-state-contract` | every claim about a live system carries the commit it was measured against |
| `integration-patterns` | when a gate or a merge pushes toward a workaround: the symptom, the established pattern, what not to do |
| `measuring-technical-debt` | the ratchet, and how a debt signal ends up unable to observe what it names |
| `design-patterns` | before writing or restructuring code: the project's design profile or a default one, and a catalog of when each pattern is needed and when it is over-engineering |
| `choosing-connectors-and-apps` | which account connectors and apps a session loads, and how a project switches one on |
| `starting-a-repository` | a new repository's first files, in the language its audience reads, with the rule a tool measures |
| `closing-a-review-loop` | why only a Stop hook cannot be skipped, and six ways a convergence gate fails closed while its header says it fails open |

## Third-party integrations

Six skills about services a project uses and does not control, in four plugins so a project
switches on only what it uses: [`payments`](plugins/payments) (Stripe Connect, Transbank
Oneclick Mall, Mercado Pago Bricks), [`booking-partners`](plugins/booking-partners) (TotalPass),
[`e-invoicing`](plugins/e-invoicing) (Peruvian electronic receipts) and
[`web-analytics`](plugins/web-analytics) (Meta Pixel). Only public documentation, rewritten,
each reference dated and cited; `make validate` refuses one that is not. Each carries a Claude
Code and a Codex manifest.

```bash
claude plugin install payments@agent-plugins        # or booking-partners, e-invoicing, web-analytics
codex plugin add payments@agent-plugins
```

## This workstation

[`plugins/workstation`](plugins/workstation) is the odd one out: six skills
about **Arch machines, KDE and XFCE,** rather than about any project — recovering the
network after a system update, pacman and wedged devices, enabling or disabling
a USB webcam per-device when one will not start, why KDE stops opening Slack
notifications after a Slack update (and a user service that rescues the clicks
Slack itself swallows), what breaks when the monitor cable moves from
one GPU to the other, why windows come back small when a monitor wakes up with a
corrupt EDID, where a sound setting actually lives when the machine keeps forgetting it, converting an Arch derivative running XFCE to plain Arch, and opening a web page
as its own desktop application with its own icon, profile and user agent.

It is here rather than in a work repository because it is about the machine, not
the employer. A colleague cloning a company repo should not inherit skills for a
desktop they do not run.

```bash
claude plugin install workstation@agent-plugins
```

## The subagents

Claude Code only: `permissionMode`, `tools` and `isolation` are its frontmatter,
and other agents have their own mechanisms.

| | |
|---|---|
| `@agent-repo-auditor` | audits a repository against the rules **it** declared for itself — read from its own `.agent-rules.toml` and prose — after detecting which practices it actually adopted. `permissionMode: plan` — reports, never edits |
| `@agent-design-reviewer` | reviews a diff or a path against the effective design profile — ranked findings with file:line, the rule and the smallest fix. `permissionMode: plan` — reports, never edits |
| `@agent-research-analyst` | evaluates external tooling by cloning and reading it. Never installs, never executes a candidate |

---

## Install

**Claude Code** — the plugin brings the skills, the subagents *and* the MCP
server:

```bash
claude plugin marketplace add git@github.com:Wil12Fred/agent-plugins.git
claude plugin install agent-toolkit@agent-plugins     # user scope: every project
```

**Codex CLI / Gemini CLI** — the skills. Both read `~/.agents/skills/`, so one
set of links covers them:

```bash
git clone git@github.com:Wil12Fred/agent-plugins.git
cd agent-plugins && mkdir -p ~/.agents/skills
for s in plugins/agent-toolkit/skills/*/; do
  ln -sfn "$PWD/$s" ~/.agents/skills/"$(basename "$s")"
done
```

**The CLI on its own**, no agent involved:

```bash
uvx --from plugins/agent-toolkit agentctl detect .
uvx --from plugins/agent-toolkit'[clipboard]' agentctl clipboard copy "hello"
```

The clipboard's X11 fallback needs `klembord`, which is why it is an extra
rather than a dependency: the Klipper path needs nothing at all.

---

## Development

One gate over every package:

```bash
make check          # lint + typecheck + tests + plugin manifests + namegate
make integration    # the suites that touch this machine and the network
make fmt            # ruff format + fix
```

Each package is independent — its own `pyproject.toml`, its own tests — and the
apps share `opscore` through a uv workspace. `plugins/agent-toolkit` deliberately
does not: a Claude Code plugin is installed by copying its directory, so it has
to carry its own dependencies.

Everything is `mypy --strict` clean. How to work here, and the one rule that
governs it, is in [`AGENTS.md`](AGENTS.md).

## Contributing

Contributions are welcome. Read [`CONTRIBUTING.md`](CONTRIBUTING.md) first. The
short version:

- **No names.** No company, product, customer, hostname, ticket key or person's
  account, anywhere. `make namegate` checks this against a denylist of SHA-256
  digests, so the gate can run in public without publishing the names.
- **Refuse rather than guess.** Missing configuration raises an error naming
  the variable. It never falls back to a default.
- **Tests are shown to fail.** Each new test names its rule, has a control, and
  was seen going red against a mutated implementation.
- **One feature per pull request.** Merging needs `make check` green and approval
  from the code owner.

Report vulnerabilities and leaked secrets privately, as described in
[`SECURITY.md`](SECURITY.md).

## The idea behind all of it

Every rule here is the residue of something that went wrong once: a green test
that measured zero, a gate wired to a signal nobody sends, a debt counter
structurally incapable of counting the debt it named.

Two principles run through them:

**A passing check proves the check passed.** Whether it proves your claim is a
separate question, and it is the one nobody asks when the result is the one they
were hoping for.

**A rule the project never adopted is not a finding.** The auditor detects what a
repository has actually taken on before judging it, and reports "did not apply"
separately from "could not measure" — because collapsing those makes a clean repo
look unexamined and an unexamined one look clean.

## Licence

MIT.
