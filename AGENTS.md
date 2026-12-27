# AGENTS — how to work in this repository

This repository is **project-agnostic by construction**, and that constraint is
the only thing keeping it useful. Everything else here follows from it.

## The one rule

**Nothing in this repository may name a company, a product, a customer, a
hostname, a ticket key or a person's account.**

Not in code, not in a docstring, not in a test fixture, not in a default value.
It is checkable, so check it before you commit:

```bash
make namegate       # every tracked file and path, against hashed names; the pre-push hook runs it too
```

The denylist holds SHA-256 digests, so the gate can run in public without
publishing what it protects. Adding a term and the exception file are described
in [`CONTRIBUTING.md`](CONTRIBUTING.md). A `grep` for names you know still
catches more than the denylist does. Run both.

**One exception, and it is narrow.** A package whose subject *is* a third-party service
(the vendor plugins `payments`, `booking-partners`, `e-invoicing`, `web-analytics`; a provider's own app) may name that service, its public hosts and
its published documentation — see *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](CONTRIBUTING.md). Who uses it, through which account, and anything learned
behind a login or under partner terms stay out, and it never becomes a default elsewhere.

Two consequences that are easy to get wrong:

- **A default is a name.** `DEFAULT_CLUSTER = "prod-cluster-7"` is somebody's
  cluster. Read it from the environment and **refuse when it is unset** — see
  *Refuse rather than guess* below.
- **A test fixture is a name.** `api.acme.com` in an assertion is the same leak
  as in source, and it is the one that survives review because nobody reads
  fixtures.

## Refuse rather than guess

A wrong default does not produce an error. It produces **an answer**, and an
answer is what a reader trusts.

Measured cases from this repository:

- an unset cluster emitted `cluster_name=""`, which matches nothing and reads
  exactly like *"there were no such logs"*;
- a JIRA client that guessed a site would report *"issue not found"* for a
  ticket that exists.

So: no default host, no default cluster, no default project, no default AVD, no
default package filter. Each raises `ConfigError` **naming the variable that
fixes it**. An error that says what broke without saying what to do about it is
half an error.

Where a "no scope at all" mode is genuinely wanted, keep **three** states rather
than two — `None` means unset and refuses, `""` means deliberately everything, a
value means that value. Collapsing the first two turns a deliberate opt-out into
an accident the day the configured value goes missing.

## Layout

```
apps/       services and CLIs sharing `opscore` through a uv workspace; `apps/tests` is `make layers`
plugins/    Claude Code and Codex plugins, installed by copying their directory
            (agent-toolkit: 12 skills, 3 subagents, the `agentctl` CLI + MCP server)
ui/         what people see, in TypeScript: the Sessions app, and the chat parts any app can use
workers/    the sessions this repository's own products run, as profiles
tools/      what is not a package: the name gate, the skill checker, a VS Code extension
specs/      designs not built yet, and the few that outlive their code (see *Specs*)
.githooks/  pre-push: the gates on what is pushed, here (`make hooks`); there is no CI
.github/    CODEOWNERS, the pull-request template
```

What each package and plugin is: [`README.md`](README.md). What each package of the session
stack may import, and must never name: [`apps/ARCHITECTURE.md`](apps/ARCHITECTURE.md).

**`plugins/agent-toolkit` is deliberately not a workspace member.** A plugin is
installed by copying its directory, so it must carry its own dependencies; the
apps share `opscore` because they are installed as packages.

## The gates

```bash
make check          # lint + typecheck + tests + plugin manifests + layers + namegate
make integration    # the suites that touch this machine: venvs, real programs, parity
make fmt            # ruff format + fix
make ui-check       # the TypeScript of `ui/`; `make ui-e2e` drives the app in a browser
```

`make check` is the bar. There is no CI: `make hooks` once per clone, and every push runs
`make check` and `make ui-check` on exactly the commits it carries. `mypy --strict` everywhere, no exceptions granted
without a comment saying which upstream package lacks annotations and why.

**Integration tests are opt-in and skip with a reason when unconfigured.** A red
that only means "not configured here" teaches people to ignore red. Four JIRA
tests were reclassified this way after extraction removed the `.env` that had
been quietly making them look like unit tests.

## Writing a test

The procedure is the `proving-a-test` skill, which lives here. What this repository adds:

Each test **names the rule it enforces** in its docstring, and where the rule
came from a real failure, says what the failure looked like. The point is not
ceremony: a test whose name is `test_parse_ok` tells a later reader nothing
about whether deleting it is safe.

**Include the control.** A suite where every case asserts the same direction
passes when the function always returns that answer. If you assert that
something is refused, assert somewhere that something else is allowed.

**A gate that has never failed is not proven, it is unmeasured.** Break it on
purpose once and watch it go red.

## Adding a package

1. `apps/<name>/` with its own `pyproject.toml`, `src/`, `tests/`, `README.md`.
2. Depend on `opscore` (`{ workspace = true }`) rather than re-vendoring
   errors, output or secrets. Three copies of an error taxonomy drift.
3. Add it to `APPS` in the `Makefile` (and to `INTEGRATION` when it has such tests) — a
   package no gate runs is a package nobody has checked. A package of the session stack also
   gets a row in `apps/tests/test_layers.py`.
4. `--json` is a **root** option, before the subcommand. A flag that exists on
   some commands and not others is one a caller cannot loop over.
5. Entry point: load the `.env`, then catch `BridgeError` and render it as a
   message with its exit code. Without that, a missing variable reaches the
   terminal as a traceback pointing at `cli.py`, which reads as *this tool is
   broken* rather than *configure it*.

## Adding a skill or a subagent

`plugins/agent-toolkit/skills/<name>/SKILL.md`. The `description` is a **router**,
not a summary: when to use it, what it does concretely, and **when not to**,
naming the alternative. See the `authoring-skills-and-subagents` skill, which is
in this repository and is the canonical version of this advice.

Skills are a cross-vendor standard, so they run unmodified in Codex, Gemini and
Cursor. Subagents do not port — `permissionMode`, `tools` and `isolation` are
Claude Code frontmatter.

Where one plugin ends and the next begins, and what each vendor loads from one:
[`plugins/README.md`](plugins/README.md).

## Where your work goes

Worktrees in `.claude/worktrees/<name>/`, notes and caches in `.work/<agent>/`, both ignored; what a
later session needs goes into the repository. Why, and for a sandboxed Codex session: the
`placing-agent-work` skill.

## Documentation and specs

- This file is read in every session: only rules, and short. A package's `README.md` is its
  front door and its living document; long reference goes to its `docs/<topic>.md`, linked.
- A spec in `specs/<name>/README.md` opens with a `Status:`. When the work lands, the same
  change moves what is still useful (decisions, limits, what is not done) into the package's
  README or `docs/`, and deletes the spec.
- Kept: a contract others build against, a spec that code or a README still cites, and a
  postponed proposal that says so.

## Declaring a rule

This repository declares its own rules in `.agent-rules.toml`, and
`agentctl rules --check .` measures the ones that can be measured. Adding a rule
there is how you make it something an auditor enforces rather than something a
reader may notice.

Two obligations when you add one:

- **Write the exceptions.** A rule without its carve-outs is a different rule,
  and the auditor will hold the repository to the stricter one.
- **Say whether it is measurable.** Only `kind = "language"` is checked today.
  Everything else is carried to the auditor as text — which is worth having, but
  it is read, not verified, and the report must say which of the two happened.

## Before you write "verified"

Read the `verifying-a-claim` skill, which lives here. It is fourteen ways a
check passed while proving nothing, and this repository produced several of them
while being built:

- a `--yes` flag that is ignored inside an agent session, so the install *looked*
  scriptable;
- a `make` guard that could never pass, because `make -C` changes the recipe's
  working directory;
- a default bound at `def` time, so an environment variable set afterwards
  changed nothing and the code looked configurable while being fixed;
- three blind string replacements that each changed something adjacent to their
  target — a self-referential constant, a substring search inside an error
  message, and a stale nested command path in user-facing help.

Every one was caught by **running the thing**, not by reading it. Run it.
