# slack-bridge

Drive agent sessions from a private Slack channel. You reply in a thread; the agent answers in
that thread. Sessions survive, so you can pick one up from your phone and keep going.

This package is Slack alone: a **channel plugin** of [`agent-sessions`](../agent-sessions) (entry point
`agent_sessions.channels`: `slack`) and the `slack-bridge` command. It imports `opscore`, `agent-sessions` and
[`slackctl`](../slackctl), which makes its calls to Slack, and names no agent: Claude Code and Codex are engine plugins of their own.

```bash
uv tool install 'apps/slack-bridge[agents,app]' # with Claude Code, Codex and the app people see
slack-bridge health
slack-bridge serve --confirm-prod-write
```

Without the extra it installs and checks itself, and `serve` says what is missing.

## What is whose

| | |
|---|---|
| tokens, the connection, messages in and out, files, MCP tools | here |
| buttons, commands, modals, home, how an answer looks | [`slack-app`](../slack-app), or another package of `slack_bridge.apps` |
| who may drive what, threads, routes, queue, ledger, notices, watchdog | `agent-sessions` |
| sessions, workers, Remote Control, what each needs from the machine | `claude-sessions`, `codex-sessions` |
| typing into a terminal | `terminals` |

`tests/parity` runs the code from before this split and the current code over one corpus of
Slack events, buttons, commands, deliveries, start-ups and command lines, and compares every
Slack call, every program run and every file. `allow.py` lists each difference with its reason.

| Command | |
|---|---|
| `slack-bridge serve` | the long-running Socket Mode listener |
| `slack-bridge health` | does every installed engine answer, how many sessions are live, and is every program they need present |
| `slack-bridge check` | build the Bolt app offline and report the resolved configuration, without a network call |
| `slack-bridge apps list` / `example` / `manifest` | the apps it runs (`--probe` asks Slack about their tokens), a commented file, and an app's manifest |
| `slack-bridge sessions …` | list, dispatch to, stop and close sessions from the terminal |
| `slack-bridge routes check` / `routes example` | validate the alert routes as `serve` would (`--workers`: what the next hand-over would do); print a commented `routes.toml` |
| `slack-bridge items list` / `items set` | the ledger of alerts and questions handed to a worker, and what became of each |
| `slack-bridge worker restart` / `worker doctor`, `remote-control check` | asked of the installed worker runtime and engine |
| `slack-bridge config show` / `config example` | every value in use and where it came from; a template |
| `slack-bridge service-unit` | print a `systemd --user` unit with **this machine's** real paths |

`slackbridge` is the old name of the command and still runs it, for one release. Only the command
was renamed: the Python package, the MCP server name, the `SLACKBRIDGE_*` variables, the
`slackbridge/` configuration and state directories, the unit name and the log names are unchanged.

## Configuration

Every command takes a global `--json` (before the subcommand:
`slack-bridge --json health`) and answers with exactly one envelope, so a script
gets structured output and a meaningful exit code from the same binary a person
reads.

Option, then environment (or a `.env` the CLI loads at startup), then a file, then the default.
Slack's own values are in `$XDG_CONFIG_HOME/slack-channel/config.toml` (or
`SLACK_CHANNEL_CONFIG`) and keep their `SLACK_*` names. What belongs to the session manager
(`SLACK_CHANNEL_ID`, `SLACK_ALLOWED_USER_IDS`, `SLACK_PRIVATE_USER_ID`, `NEW_SESSION_*`,
`SLACK_WATCHDOG_SECONDS`, `SLACK_ALERTS_*`, `SLACKBRIDGE_*`) is still read under those names;
`config show` says what replaces each.

### Required

| | |
|---|---|
| `SLACK_BOT_TOKEN` | `xoxb-…`. **The bridge posts with this one.** Reply parsing separates your instructions from the bridge's own posts by `bot_id`/`app_id`; posting as the user makes them indistinguishable and the parser re-ingests its own output in a loop. |
| `SLACK_APP_TOKEN` | `xapp-…` with `connections:write`, for Socket Mode |
| `SLACK_CHANNEL_ID` | the private session-control channel, where the bridge also says how it is. Any other channel is ignored unless a route claims it; the app's Messages tab is taken from the people named below |
| `SLACK_ALLOWED_USER_IDS` | Slack **user ids** allowed to drive sessions. An allowlist, not a channel check |

### Optional

| | Default | |
|---|---|---|
| `SLACK_TOKEN` | keyring | `xoxp-…`, your own identity. Only where the *user* must be the author — Slack lets each identity delete only what it wrote |
| `SLACK_KEYRING_SERVICE` / `SLACK_KEYRING_ACCOUNT` | `slack-user-oauth` / `$USER` | where the user token lives in the OS keyring |
| `SLACK_SURFACE` | the only one installed | the package that draws the app, or `none` for messages only. With none installed, `serve` refuses to start |
| `SLACK_BOT_USER_ID` | — | the app's own user id, never allowlisted |
| `SLACK_PRIVATE_USER_ID` | — | fallback single-user allowlist, and the `<@id>` mention prefix |
| `SLACK_PRIVATE_EMAIL` | — | DM recipient when no channel is configured |
| `SLACK_REPLY_CHECK` | unset | command that must approve an MCP `slack_reply`/`slack_edit` of `kind=answer` (text, then `sources:` one per line, on stdin; `--kind answer`; passes on exit 0 with a last JSON line whose `grounded`, or `data.grounded`, is `true`). **Unset refuses answers**; exactly `off` posts them unchecked. `ask`/`escalate` are not checked |
| `NEW_SESSION_CWD` | cwd | where a session started from Slack begins |
| `NEW_SESSION_TERMINAL` | `auto` | terminal to open for a new session |
| `SLACK_WATCHDOG_SECONDS` | `600` | how long before a silent session is reported stuck |
| `SLACK_RESUME_TIMEOUT` | `900` | how long a resumed turn may take |
| `CLAUDE_BIN` / `CODEX_BIN` | `claude` / `codex` | override when they are not on `PATH` — Codex in particular installs under a *versioned* nvm bin |
| `CLAUDE_HOME` / `CODEX_HOME` | `~/.claude` / `~/.codex` | where session state is read from |
| `OPSCORE_ENV_FILE` | project root `.env` | read configuration from somewhere else |

Required scopes for the bot token: `users:read.email`, `im:write`, `chat:write`,
`im:history`. `slack-bridge check` verifies them without posting anything.

## Several apps

One bridge can run several Slack apps, each with its own connection, people and destination: the session
manager, an application over HTTP, or a plugin. [`docs/several-apps.md`](docs/several-apps.md) says how;
without its file there is the one app of the variables above.

## Alert routes

Besides the control channel, the bridge can watch team channels for alerts and hand each one,
and every reply in its thread, to a **worker session** it starts and owns. It never writes to
the watched channels.

Routes live in `$XDG_CONFIG_HOME/slackbridge/routes.toml` (or `SLACKBRIDGE_ROUTES_FILE`), or in
each project's own repository
([workers of several projects](../agent-sessions/README.md#workers-of-several-projects)).
Start from [`routes.example.toml`](routes.example.toml) and run `slack-bridge routes check`:
`serve` refuses to start on anything that would route silently wrong. **A channel a route claims
belongs to it, the control channel included.**

Every key, how a worker is launched, checked and restarted, and what is recorded for each item:
[`docs/alert-routes.md`](docs/alert-routes.md).

## What it needs from the machine

**Checked at startup, not discovered later.** `serve` refuses to start when
something required is missing, and names the install command:

```
$ slack-bridge serve --confirm-prod-write
error cannot start: tmux not installed

  REQUIRED: tmux — typing a reply into a session that is already running
      install: apt install tmux · pacman -S tmux · brew install tmux
  optional: qdbus — finding sessions running in a KDE terminal window …
      install: part of Plasma: apt install qdbus-qt6 · pacman -S qt6-tools
```

| | | |
|---|---|---|
| one engine's programs (`claude` and `tmux`, or `codex`) | required | there is nothing to drive without one |
| `qdbus` (`qdbus6`) | optional | finding sessions in a KDE terminal window. Without it only tmux sessions are discoverable — it starts and says so |

Each engine lists its own (`agent-sessions engines`).

The required/optional split is the point. Before this check existed the bridge
connected to Slack, reported itself healthy, and failed on the *first dispatch* —
which from Slack is indistinguishable from the agent ignoring you. But refusing
over `qdbus` would be worse than the problem: nobody needs KDE to drive a session
from their phone, so that one warns and continues.

`slack-bridge health` reports the same table any time, so "why did my reply do
nothing" has an answer before you go reading logs.

It is written for a Linux workstation. On macOS the `tmux` path should work and
the desktop discovery will not; nobody has tried it. Saying so here rather than
letting you find out is the point.

## Install as a service

```bash
mkdir -p ~/.config/systemd/user
slack-bridge service-unit > ~/.config/systemd/user/slackbridge.service
systemctl --user daemon-reload
systemctl --user enable --now slackbridge.service
journalctl --user -u slackbridge.service -f
```

The unit is **printed rather than shipped** so you read it before installing it,
and because it resolves paths on *this* machine. A unit copied from someone
else's starts and then cannot find either agent binary.

## Updating the service, and going back

From the checkout the unit runs from. Stop first: the state file has one service.

```bash
systemctl --user stop slackbridge.service
git merge --ff-only <new>                    # going back: git switch --detach <old>
uv sync --all-packages                       # never skip it: packages and entry points change
.venv/bin/slack-bridge check                 # tokens, routes, handlers; connects to nothing
.venv/bin/slack-bridge routes check --workers # every worker `inject` or `launch`, no warning new
systemctl --user start slackbridge.service
journalctl --user -u slackbridge.service -n 30
```

Going back is the same in reverse, the `uv sync --all-packages` included: code from before the
split finds its engines under another entry-point group. No file needs editing either way. Old
code reads the state file as it is (it ignores the `source` of a queued entry) and leaves the
`.lock` beside it alone.

When the sync was forgotten after updating, every command says `run uv sync --all-packages`
instead of failing on an import, and `serve` refuses when it finds no engine. After going back,
the old code cannot say so: it starts, and answers "no agent engine is installed" in its log.
Installed as a tool instead of from a checkout: `uv tool install --reinstall
'apps/slack-bridge[agents,app]'` in place of the sync.

### Upgrading to the `slack-bridge` name

The command was `slackbridge`; it is `slack-bridge` now, and `slackbridge` still runs it for one
release. Workers and skills are now told to run `slack-bridge` (to record an item, to restart a
worker), so **before restarting the listener on this release**, make sure `slack-bridge` is on
the workers' `PATH`: reinstall the tool (or `uv sync --all-packages` in the checkout), or put a
`slack-bridge` link or wrapper next to `slackbridge`. Or set `SLACKBRIDGE_BIN` to the program
they should run.

An installed unit keeps working: its `ExecStart` runs `slackbridge`, the alias. Regenerate it
with `slack-bridge service-unit` (the unit keeps its name, `slackbridge.service`), then
`systemctl --user daemon-reload`, before the alias is removed.

## Development

```bash
cd apps/slack-bridge
uv sync
uv run pytest                    # unit tests, offline
uv run pytest -m integration     # e2e, clean environments, and parity (about two minutes)
uv run ruff check src tests
uv run mypy src                  # strict
```

The e2e are opt-in because they depend on the machine: they run the installed
binary the way systemd would, read the real agent state, and drive a genuinely
stripped `PATH` to prove the refusal. A missing token or binary **skips with a
reason** rather than failing — a red that only means "not configured here"
teaches people to ignore red.
