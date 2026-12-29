# Alert routes

Besides the control channel, the bridge can watch team channels for alerts and hand each
one — and every reply in its thread — to a **worker session** it starts and owns. By default
the worker is an interactive Claude session in a **detached tmux session** named after it:
nothing opens on screen, and `tmux attach -t support-worker` shows it (Ctrl-b d detaches).
The bridge never writes to the watched channels, and never types into a session that merely
shares the worker's name. It keeps the worker in the route's permission mode, because a
worker someone Shift+Tab'd into `manual` stops on prompts nobody sees.

## The routes file

Routes live in `$XDG_CONFIG_HOME/slackbridge/routes.toml` (or `SLACKBRIDGE_ROUTES_FILE`).
[`routes.example.toml`](../routes.example.toml) is the commented template for a Claude worker;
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
| `tools` | Claude Code's default set | Claude Code: list of built-in tool names → `--tools` (an allow-list; `[]` is none, so a tool a later release adds is not given). A headless Codex worker takes `[]` only: every feature that gives it a tool (shell, code mode, image viewer, web search, ...) off |
| `restricted`, `disable_slash_commands` | `false` | Claude Code: `--restricted` (file tools kept to `cwd` and `add_dirs`, no settings file but `settings`, no cross-session socket: no other session can list or message it), `--disable-slash-commands` |
| `add_dirs` | | Claude Code: absolute directories → one `--add-dir` each |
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

## A tmux worker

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

## Restarting a worker

`slack-bridge worker restart --session <name> --confirm-prod-write` restarts a tmux worker
on its recorded session (a new `--settings` allowlist only applies after one). Its steps:
`idle`, `exit sent`, `stopped`, `stale tmux session killed`, `env: removed N session vars`,
`launched`, `running`, and `renamed from …` when Claude came back under another name.

## Launching from inside a Claude session

A Claude Code session exports `CLAUDECODE` and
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

## A background worker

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

## What became of each item

The worker records what it did with each item through the ledger CLI the prompt names:
`slack-bridge items set <CHANNEL:TS> --status in-progress` when it takes one, then the final
status (`done`/`skipped` for a question; the tracker's status or `taken-by-other` for an
alert). On start the catch-up re-sends every item of its window whose thread is still empty
and whose ledger entry only the bridge ever wrote; one the worker touched, or with any
reply, is not. A live redelivery of a known item is never sent twice.
