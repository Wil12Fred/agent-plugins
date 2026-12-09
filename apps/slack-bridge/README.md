# slack-bridge

Drive agent sessions from a private Slack channel. You reply in a thread; the agent answers in
that thread. Sessions survive, so you can pick one up from your phone and keep going.

This package is Slack alone: a **channel plugin** of [`agent-sessions`](../agent-sessions) (entry point
`agent_sessions.channels`: `slack`) and the `slack-bridge` command. It imports `opscore` and `agent-sessions`
and names no agent: Claude Code and Codex are engine plugins of their own.

```bash
uv tool install 'apps/slack-bridge[agents]'     # with Claude Code and Codex
slack-bridge health
slack-bridge serve --confirm-prod-write
```

Without the extra it installs and checks itself, and `serve` says what is missing.

## What is whose

| | |
|---|---|
| tokens, the app, buttons, commands, modals, home, files, MCP tools | here |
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
| `SLACK_CHANNEL_ID` | the private session-control channel. Everything else is ignored |
| `SLACK_ALLOWED_USER_IDS` | Slack **user ids** allowed to drive sessions. An allowlist, not a channel check |

### Optional

| | Default | |
|---|---|---|
| `SLACK_TOKEN` | keyring | `xoxp-…`, your own identity. Only where the *user* must be the author — Slack lets each identity delete only what it wrote |
| `SLACK_KEYRING_SERVICE` / `SLACK_KEYRING_ACCOUNT` | `slack-user-oauth` / `$USER` | where the user token lives in the OS keyring |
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

## Alert routes

Besides the control channel, the bridge can watch team channels for alerts and hand each
one — and every reply in its thread — to a **worker session** it starts and owns. By default
the worker is an interactive Claude session in a **detached tmux session** named after it:
nothing opens on screen, and `tmux attach -t support-worker` shows it (Ctrl-b d detaches).
The bridge never writes to the watched channels, and never types into a session that merely
shares the worker's name. It keeps the worker in the route's permission mode, because a
worker someone Shift+Tab'd into `manual` stops on prompts nobody sees.

Routes live in `$XDG_CONFIG_HOME/slackbridge/routes.toml` (or `SLACKBRIDGE_ROUTES_FILE`).
[`routes.example.toml`](routes.example.toml) is the commented template for a Claude worker;
`slack-bridge routes example` prints the session manager's, with the keys of the installed runtimes. Per
route:

| key | | |
|---|---|---|
| `name`, `channels`, `session`, `cwd`, `instructions` | required | `cwd` absolute and existing; `session` is the worker's name — not a terminal session's |
| `trigger` | required unless every channel has its own | phrase making a top-level message an alert |
| `channel_triggers` | | `{ C… = "*" }`: per channel; `*` = every top-level human message is a question |
| `test_channels`, `ignore_users` | | the prompt says "test"; posts by these users are never routed |
| `from` | | Slack user ids: **only** they open items, and their thread replies are routed — the operator's own requests (the prompt says so). Must not overlap `ignore_users`; a post made through an app's API under their name (`bot_id` set) is not theirs and is ignored, so the worker never routes itself |
| `terminal` | `tmux` | `tmux` (detached tmux session, attach on demand) or `background` (`claude --bg`, for a machine without tmux) |
| `permission_mode` | `auto` | `acceptEdits`, `auto`, `bypassPermissions`, `manual`, `dontAsk`, `plan` |
| `permission_prompts` | `none` under `dontAsk` | `host` or `none` → `--permission-prompts` |
| `settings` | | absolute path of an existing file → `--settings` |
| `plugin_dirs` | | Claude Code: list of absolute plugin directories → one `--plugin-dir` each, for this worker only. Load `plugins/agent-sessions` and `plugins/slack-bridge` here rather than user-wide (the latter's hook would deny the user's own Slack connector). Codex has no per-launch plugin: its plugins are per user |
| `setting_sources` | | `user`/`project`/`local`, list or `"a,b"` → `--setting-sources`. Allow-lists **merge** across sources, so a user-level `Bash(*)` reaches the worker unless `user` is left out |
| `follow_thread_days`, `backfill_hours`, `seed_state` | `5`, `24`, — | thread follow window, catch-up window on start (0 = off), read-only seed of tracked threads |

**A channel a route claims belongs to it, the control channel included**: nothing there
opens a new session any more. Put the control channel in a route with `trigger = "*"` and
`from = [<your id>]` and your messages there become requests to the worker instead.

`serve` refuses to start on anything that would route silently wrong: an unknown mode, a
missing settings file, a channel two routes claim, a trigger for a channel the route does
not watch, two routes giving one worker different launch options. An unknown key is a
warning. Without the file, the legacy `SLACK_ALERTS_*` variables still
make one equivalent route named `env`, in `auto` mode; with it, they are ignored and a
warning names them.

**Before every hand-over, a tmux worker** (the default) is checked: the tmux session with
its name must run the Claude session id the state file recorded for it — anything else with
that name is not ours, and is neither typed into nor killed (the item is marked
`dispatch-error`). Its live mode is read from the pane's footer. Measured with Claude Code
2.1.332 and tmux 3.8:

| the worker is… | the bridge | because |
|---|---|---|
| not running | `tmux new-session -d -s <session> -c <cwd> env -u CLAUDECODE -u … claude <route flags> --resume <recorded sid> <prompt>` (`--session-id <new uuid>` the first time) | Claude submits a command-line prompt itself (busy 0.6 s after the launch; listed 1.2 s after a bare launch), so nothing waits on the TUI; an interactive `--resume` keeps the same session id |
| ours, in the route's mode | types the prompt in (`tmux send-keys`), idle or busy | text sent mid-turn is queued by Claude itself and answered after the turn |
| ours, in another mode, idle | `tmux kill-session`, then the launch above with `--resume` | the footer shows a Shift+Tab at once; the transcript only records it with the next prompt, and calls `manual` `"default"` |
| ours, in another mode, mid-turn | queues it; the drainer retries | killing it would lose the turn |
| launched seconds ago, not listed yet | queues it | a second launch would start a second worker |

On start, after the listener connects, every tmux worker that is not running is launched
(no prompt), and then the catch-up runs. The worker's session id and tmux session name are
kept in the alerts state file, so a relaunch resumes the same conversation.

Typing `/clear` in a worker's pane is safe: its process is followed to the new session. To start
empty from outside: `slack-bridge worker restart --fresh`. A pane running another session is never
killed.

`slack-bridge worker restart --session <name> --confirm-prod-write` restarts a tmux worker
on its recorded session (a new `--settings` allowlist only applies after one). Its steps:
`idle`, `exit sent`, `stopped`, `stale tmux session killed`, `env: removed N session vars`,
`launched`, `running`, and `renamed from …` when Claude came back under another name.

**Launching from inside a Claude session.** A Claude Code session exports `CLAUDECODE` and
`CLAUDE_*` variables (`CLAUDE_CODE_SESSION_ID`, `CLAUDE_CODE_MESSAGING_SOCKET`, …) to
everything it starts. Measured 2026-11-28: a worker that inherits them is treated as a
**child** of that session, so `--name` is ignored and `/rename` in either renames both. A
tmux server first started from such a shell keeps them in its *global* environment and gives
them to every later session, whoever launches it. So every launch:

- runs the worker under `env -u` for each session variable (the measured list always, plus
  any other `CLAUDE_*` present). The rule is deny-by-default: user-level settings that share
  the prefix, such as `CLAUDE_CONFIG_DIR`, pass only because they are on the `KEEP_VARS`
  allowlist in `claude_sessions.cleanenv`. If a new setting is being stripped, add it there;
- runs tmux itself with a clean environment, so a server it starts is clean;
- removes them from tmux's global environment (`tmux set-environment -gu`). A failure is
  reported as a restart step and does not block the launch.

`worker restart` will not `/rename` a worker when another live session has the same name or
is the session the worker inherited. Renaming would rename both, so it reports the link
instead. `slack-bridge worker doctor` is read-only. For each worker it shows the pane pid,
the session variables in its environment (`/proc`, Linux only, `unknown` elsewhere), the
tmux global environment, and any name carried by two live sessions. It exits 1 when
anything is tainted.

**A background worker** (`terminal = "background"`) is found by name in
`claude agents --json --all` and its mode read from the last `"permissionMode"` of its
transcript:

| the worker is… | the bridge runs | because |
|---|---|---|
| not there | `claude --bg <route flags> [--resume <last sid>] <prompt>` | a resumed copy keeps the conversation |
| stopped, right mode | `claude --bg --resume <full sid> <prompt>` — **no flags** | any flag, even the same ones, starts a copy; a short id does too |
| alive and idle, right mode | `claude stop <id>`, then the same | resuming a live session starts a copy |
| in another (or unreadable) mode, or launched with other saved options | stop if alive, then `claude --bg <route flags> --resume <sid> <prompt>` | the copy has the history and the route's mode |
| busy | queue it (in the state file); a drainer delivers the queue as one prompt when idle | resuming a busy session starts a copy instead of delivering |

The worker records what it did with each item through the ledger CLI the prompt names:
`slack-bridge items set <CHANNEL:TS> --status in-progress` when it takes one, then the final
status (`done`/`skipped` for a question; the tracker's status or `taken-by-other` for an
alert). On start the catch-up re-sends every item of its window whose thread is still empty
and whose ledger entry only the bridge ever wrote; one the worker touched, or with any
reply, is not. A live redelivery of a known item is never sent twice.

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
'apps/slack-bridge[agents]'` in place of the sync.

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
