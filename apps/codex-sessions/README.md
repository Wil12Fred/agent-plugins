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
codex-sessions archive <sid>                  # hide it; the transcript stays
codex-sessions new "prompt" --cwd DIR
codex-sessions health                         # what is installed and what is not
codex-sessions config show | example
```

`<sid>` is an id or a unique prefix; an ambiguous one is refused and lists the candidates.
`--json`, `--quiet`, `--binary` and `--home` go before the subcommand. The writes (`send`,
`stop`, `close`, `archive`, `new`) refuse without `--confirm-prod-write`; `--dry-run` says what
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
| `start_window` | `CODEX_SESSIONS_START_WINDOW` | `120` | how late a client marks its session |
| `active_window` | `CODEX_SESSIONS_ACTIVE_WINDOW` | `10` | how recent a transcript counts as busy |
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

## Running a worker as an agent

`agent = "<absolute folder>"` runs the worker as that agent profile (`opscore.agentprofile`),
passed as `--config` overrides: the prompt as `developer_instructions`, the servers as
`mcp_servers.*`, and the `[codex]` table's `model`, `sandbox` and `reasoning_effort`. The
worker's own `model`, `sandbox` and `config` win, so a deployment can correct a profile.
Codex takes no per-session skill list (it reads `.agents/skills`): a profile's skills are
reported as a warning. `mcp_servers = { <capability> = <url> }` maps the capabilities.

## Library

| Module | Does |
|---|---|
| `transcripts` | parse sessions, find one by id, its last turn |
| `processes` | which running client has which session |
| `state` | Codex's local databases: names, archive, running turns |
| `drive` | type into a live client, resume, start, wait for the answer |
| `listing` | rows |
| `sessions` | all of the above under one name |
| `engine` | the plugin, under the `agent_sessions.engines` entry point (and the previous group) |
| `workerspec` | a worker's route keys, their validation, its `codex` command line |
| `runtime` | the worker plugin, under the `agent_sessions.workers` entry point as `codex` |

A client that could be two sessions, or a session that could be two clients, is never typed
into or ended: the pid would be a guess.

A client is paired with its thread by the answers it showed: it logs each one's time and size under
its pid, and the transcript has the same. Only a client that showed nothing yet is paired by when
it started. After `/resume` inside a client, the new thread is known once it has answered twice; after
`/new`, the client is nobody's until then.
