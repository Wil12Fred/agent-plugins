# codex-sessions

Find, drive and archive Codex sessions: those open in a terminal are typed into, closed ones
are resumed. It also keeps named Codex **workers** alive for the session manager. Needs `opscore` and `terminals` from this repository, and no conversation service.

## Command

```bash
codex-sessions list [--all] [--project DIR]   # newest first
codex-sessions last <sid>                     # its last answer; runs nothing
codex-sessions send <sid> "instruction"       # typed if open, resumed if not
codex-sessions stop <sid>                     # press ESC in its terminal
codex-sessions close <sid>                    # end its client
codex-sessions archive <sid>                  # put it out of the way
codex-sessions unarchive <sid>                # and bring it back
codex-sessions delete <sid>                   # gone for good, transcript included
codex-sessions new "prompt" --cwd DIR
codex-sessions health                         # what is installed and what is not
codex-sessions config show | example
```

`<sid>` is an id or a unique prefix; an ambiguous one is refused and lists the candidates.
`--json`, `--quiet`, `--binary` and `--home` go before the subcommand. The writes (`send`,
`stop`, `close`, `archive`, `unarchive`, `delete`, `new`) refuse without `--confirm-prod-write`; `--dry-run` says what
they would do.

Exit codes: 4 no such session, or not open; 5 unconfirmed; 7 ambiguous id or bad argument;
8 no answer in time, which does not mean it did not happen.

## Configuration

Option → environment → `$XDG_CONFIG_HOME/codex-sessions/config.toml` (or the file in
`CODEX_SESSIONS_CONFIG`) → default.

| Key | Variable | Default | |
|---|---|---|---|
| `binary` | `CODEX_BIN` | `codex` | the program |
| `home` | `CODEX_HOME` | `~/.codex` | where Codex keeps its sessions; passed on to it |
| `timeout` | `CODEX_SESSIONS_TIMEOUT` | `900` | seconds a `codex exec` may take |
| `wait` | `CODEX_SESSIONS_WAIT` | `900` | seconds to wait for an open session |
| `poll` | `CODEX_SESSIONS_POLL` | `3` | seconds between looks |
| `start_window` | `CODEX_SESSIONS_START_WINDOW` | `120` | legacy compatibility setting; it does not decide whether a thread is open |
| `active_window` | `CODEX_SESSIONS_ACTIVE_WINDOW` | `10` | activity fallback for details; it does not decide whether a thread is open or busy in a row |
| `worker_ready_wait` | `CODEX_SESSIONS_WORKER_READY_WAIT` | `20` | how long a launched worker may take to take a prompt |
| `reply_language` | `CODEX_SESSIONS_REPLY_LANGUAGE` | | asks `send` and `new` for a language |
| `reply_suffix` | `CODEX_SESSIONS_REPLY_SUFFIX` | | added to every instruction |
| `exec_args` | `CODEX_SESSIONS_EXEC_ARGS` | | extra `codex exec` arguments, e.g. `["-m", "…"]` |

How a terminal is typed into is configured in [`terminals`](../terminals).

## Workers

A route of the session manager with `worker = "codex"` gets an interactive `codex` in a detached
tmux session named after it (`tmux attach -t <session>` to watch it). The session manager
declares and starts it; this package only knows how:

```toml
[[route]]
worker   = "codex"
session  = "support-codex"        # also the tmux session name
cwd      = "/abs/path"
sandbox  = "workspace-write"      # read-only | workspace-write | danger-full-access
approval = "never"                # the default: nobody sits at a worker's terminal
model    = "…"                    # optional, as `profile` is
config   = ['mcp_servers.x.url="http://127.0.0.1:8000/mcp"']   # `codex --config` overrides
```

| The next prompt finds | It |
|---|---|
| no tmux session | launches `codex resume <thread>` (a new thread the first time), then types the prompt |
| a pane with no Codex in it | relaunches the same way; within the launch grace it waits instead |
| a turn running (its `• Working (… esc to interrupt)` status), or no composer, or a thread still opening | keeps the prompt queued; types nothing (past the launch grace: a person must look, and `restart` clears it) |
| Codex started with other options than declared | relaunches it on its thread with the declared ones |
| Codex idle | types the prompt into it |

A prompt is never put on the command line: it is typed once the composer — a `›` line framed by
two rules — is on screen and Codex has finished opening its thread (`worker_ready_wait`); until
then it stays queued. A launch whose Codex exits at once is a failure, not a delivery; the thread
is kept and counted: only two failed resumes in a row drop it. A thread Codex no longer has
(deleted, archived) is not resumed: a new one is started, and the warning says so. A turn left
open that cannot be told the running Codex's is neither typed into nor waited on: a person looks,
and `restart` clears it. Status lines are read only below the last prompt: an answer may quote them. A fresh Codex writes no transcript until its first message: its
thread is adopted when it appears, right after that message is typed.

A killed Codex can outlive its tmux session until its running command ends, holding its thread:
a relaunch waits for it (then terminates it), and meanwhile any other resume of that thread is a
conflict that keeps the prompt queued. A turn cut short stays open in the transcript; only a turn
written by the running process counts. `restart` waits for a turn to end and resumes the thread
(`fresh`: a new one); a dialog is not waited for, since nothing in it ends by itself.

An interactive worker's permission prompt is read from its terminal because Codex does not store it
in `state_5.sqlite`. Listings, activity and events expose `needs` with `kind="permission"` and
`permission={id, tool, text}`; `text` retains the complete command and reason, or the complete MCP
question and fields. `answer_permission` re-reads the terminal before typing option 1 (or ESC to
refuse), and refuses without typing if the dialog changed.

### A headless worker: one keyed session

`terminal = "headless"` is a worker with no process between turns, for a **keyed** profile of
the session manager (one session per key a channel gives, `specs/app-channel`). The runtime's
`converse` runs each message through the official CLI only, signed in as its owner:

```bash
# first message of a key: a new thread; its id is the first JSONL event (thread.started)
codex exec --sandbox read-only --json --skip-git-repo-check --ignore-user-config --ignore-rules \
  --output-schema <profile schema> -c sandbox_mode="read-only" -c approval_policy="never" \
  -c mcp_servers={} [-c developer_instructions="<instructions_file>"] [--model M] -- "<message>"
# every later message: the same flags (no --sandbox: resume does not take it), on the thread
codex exec resume <same flags> -- <thread id> "<message>"
```

stdin is `/dev/null` (with a pipe there the CLI waits for it), and nothing of the user's Codex
configuration applies (`--ignore-user-config`: no MCP server, no other model or approval;
sign-in still comes from `CODEX_HOME`). The answer is the agent's last message, parsed as JSON
(not an object: `schema_mismatch`), relayed as one `json.delta` (the CLI streams no partial
message), then `usage`; a failed turn maps to the model gateway contract: usage limit of the
plan -> `budget` (not retryable), 429 / rate limit -> `upstream` (retryable), a schema the CLI
refuses -> `invalid_schema`, signed out -> `unconfigured`. The record is
`{"sid", "transcripts"}`; `switch` makes an earlier thread of the key current again, or none.

```toml
[profile.tutor]
engine = "codex"
terminal = "headless"                 # required
cwd = "/srv/tutor/codex-cwd"          # an EMPTY folder outside any git repository; required
instructions_file = "/srv/tutor/tutor.md"   # every turn's developer instructions; optional
model = "…"                           # optional: `agent-sessions models --engine codex`
keyed = true
output_schema = "/srv/tutor/tutor.schema.json"   # strict: additionalProperties false, all required
archive_offline_after = "10m"
archive_idle_after = "30m"
```

`sandbox` other than `read-only`, `approval` other than `never`, `config`, `profile`, `agent`
and `mcp_servers` are refused on a headless worker; so is a `cwd` that is not empty or lies in
a git repository. `models()` lists what `codex debug models` shows for the signed-in account
(`visibility = "list"`), each available when `codex login status` succeeds.

Measured with codex-cli 0.174.0 (2026-12-08): a first turn 5.6 s, its resume 4.7 s
(`tests/fixtures/exec-*.jsonl`, ids scrubbed). `tests/test_structured.py` replays them with a
fake `codex` on PATH; `CODEX_SESSIONS_LIVE=1 uv run pytest -m integration
tests/test_structured.py` runs the real CLI. Limits found: `--output-schema` is strict mode
(an object without `additionalProperties: false`, or a property missing from `required`, fails
the turn with `invalid_json_schema`, so it is refused before a process is spent); `codex exec
resume` prints a warning that the thread "is configured to ask a human for approval" even with
`approval_policy="never"` (harmless: read-only, nothing to approve); the model list comes from
a `debug` subcommand, not a stable interface; without it the profile's own list is used.

### `transport = "app-server"`: a kept process per key

`transport = "app-server"` (a headless worker only; `exec` by default) runs the same turn on a
kept `codex app-server` (JSON-RPC over stdio, `codex_sessions.appserver`): one process per
worker and key, so a key's MCP server answers for that key alone; it stays up between messages
with the thread loaded and its MCP servers started, and the answer streams
(`item/agentMessage/delta`, relayed as a `json.delta` each time the object grows). A process
idle for 10 minutes is closed; one that dies, or whose launch changed (the instructions or MCP
file), is replaced on the next turn. A thread `codex exec` wrote is resumed (`thread/resume`),
so switching transport keeps a key's conversation.

The app-server has no `--ignore-user-config`: it is started with the same `-c` overrides as
`exec` (read-only, approvals never, `mcp_servers={}` then the worker's own servers, every
built-in tool off with `tools = []`, the instructions) and `features.memories=false`; a request
the server makes of the client (an approval) is refused. The user's own `model` and
`model_reasoning_effort` still apply where the worker sets none.

Measured with codex-cli 0.180.0 (2026-12-31, a tutor's instructions, schema and MCP server, the
account's default model at low effort): after the first turn, first text 0.9-1.5 s and the
whole answer 2.0-2.6 s, against 4-6 s and 5-7 s with `exec resume`. A slower model keeps its own
thinking time (gpt-6.2-sol: first text about 4 s; a turn that calls a tool 25-30 s).

An `mcp_config` server's `env` is one inline table (`-c mcp_servers.<n>.env={"K" = "v"}`): as
dotted keys (`env."K"="v"`) Codex 0.180.0 gives the server no variable, and a server that needs
one closes before the handshake, so the turn runs with no tool and says nothing of it. Its tools
are approved (`default_tools_approval_mode="approve"`): with approvals never and nobody to ask,
Codex refuses every call otherwise.

## Running a worker as an agent

`agent = "<absolute folder>"` runs the worker as that agent profile (`opscore.agentprofile`),
passed as `--config` overrides: the prompt as `developer_instructions`, the servers as
`mcp_servers.*`, and the `[codex]` table's `model`, `sandbox` and `reasoning_effort`. The
worker's own `model`, `sandbox` and `config` win, so a deployment can correct a profile.
Codex takes no per-session skill list (it reads `.agents/skills`): a profile's skills are
reported as a warning. `mcp_servers = { <capability> = <url> }` maps the capabilities.

The Sessions API's model switch is the same operation as typing `/model` in an open Codex
terminal. It refuses a running turn, a non-terminal `codex exec` holder, and models or efforts
absent from `codex debug models`; listed local models are valid when Codex reports them.

## Library

| Module | Does |
|---|---|
| `transcripts` | parse sessions, find one by id, its last turn |
| `processes` | which running client has which session |
| `state` | Codex's local databases, only read: names, archive, running turns |
| `saved` | archive, bring back and delete, with Codex's own commands |
| `drive` | type into a live client, resume, start, wait for the answer |
| `listing` | rows |
| `sessions` | all of the above under one name |
| `engine` | the plugin, under the `agent_sessions.engines` entry point (and the previous group) |
| `workerspec` | a worker's route keys, their validation, its `codex` command line |
| `runtime` | the worker plugin, under the `agent_sessions.workers` entry point as `codex` |
| `structured` | a headless keyed turn: its `codex exec` command, its JSONL read as `start`, `json.delta`, `usage`; failures as contract codes |
| `appserver` | the kept `codex app-server` per key of a `transport = "app-server"` worker; a turn on it as `exec`'s JSONL |

A listed session is read from the two ends of its transcript (`transcripts.scan_session`): its
description and first prompt from the start, its answer, context, folder and model from the end
back, and only the lines that could say one are parsed. Field for field it is what reading every
line gives (`parse_session`, kept as the reference the tests hold it to, and agreed on all 234
transcripts of a machine): 192 transcripts, 1 GB, were listed in 2.3 s and are in 0.09 s (measured
on 2026-12-26). One that never says something, as one opened by an agent with no prompt a person
wrote, is still read through from that end.

### Open, busy, idle and closed

The primary source of whether a thread is open, and of the PID offered for it, is the kernel's file
descriptor table. A thread is **open** when a running Codex process has its
`sessions/.../rollout-<timestamp>-<sid>.jsonl` file in `/proc/<pid>/fd`, and the corresponding
`/proc/<pid>/fdinfo/<fd>` access mode is read-write (`O_RDWR`). A read-only descriptor held by an
editor or an inspection tool does not count. A process that has gone away while `/proc` is read is
ignored. **Busy** means open plus the turn state in Codex's turn log; **idle** means open with no
running turn; **closed** means no process holds the rollout, regardless of its age. Codex clients
started without `-c` overrides can delegate to a shared `codex app-server --listen unix://` daemon:
the daemon may hold a rollout after the client closes, which is not proof that a person can type to
that thread. For an interactive client that holds no rollout, the old answer-evidence and start-time
matching is retained as the one documented exception; it identifies the client, not a file holder.

Codex 0.177.4 was measured before this definition was implemented:

| Case | Observation |
| --- | --- |
| New interactive client before its first message | No rollout is held, so no thread is listed. |
| First answer | Its rollout is held read-write. |
| `/new`, before the new answer | The old rollout remains held. |
| `/new`, after the new answer | Both rollouts remain held at least 20 seconds. |
| Client closed | Neither rollout remains held. |
| `codex exec`, during / after its turn | Its rollout is held read-write during the turn, then no process holds it. |
| 11 current interactive clients | 11 of 11 mapped to one read-write rollout each; each matched its `resume` argument and worker record. None of the other 95 threads was held. |
| Plain client using the shared app-server | The client held no rollout; the daemon held it, including after client close. This is not client liveness. |
| Client with `-c` overrides | The client held its own rollout read-write. |
| `/resume` to another thread; client with subagents | Not measured in the throwaway run. The unit contract excludes child rollouts from the displayed root. |

One client can hold more than one root rollout after `/new`, but it displays and accepts input for
only one. The matcher chooses that root from the newest answer the client displayed, using
`evidence.py`; if that does not distinguish roots, it uses the newest rollout write. A tie gets no
PID. A rollout whose `attached_thread_parent_id` or `thread_spawn_edges` identifies it as a child is
not a second displayed session. Those tables describe parentage, not liveness.

Codex's `state_5.sqlite` `threads` table has no active or PID column. Its app-server
`ThreadStatus` (`notLoaded`, `idle`, `systemError`, `active`) is local to the server connection:
an independently started app-server reported `notLoaded` for all 100 threads, including the 11
held by other Codex processes. The daemon protocol also reports `activeFlags` such as
`waitingOnApproval` and `waitingOnUserInput`, with `thread/status/changed` and
`item/commandExecution/requestApproval`; it is the eventual source for daemon-owned threads, but
the daemon socket was not accessible from a plain client (WebSocket handshake failed), so it is
documented only and not used here.
