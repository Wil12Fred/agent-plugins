# codex-sessions

Find, drive and archive Codex sessions: those open in a terminal are typed into, closed ones
are resumed. Needs `opscore` and `terminals` from this repository, and no conversation service.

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
| `reply_language` | `CODEX_SESSIONS_REPLY_LANGUAGE` | | asks `send` and `new` for a language |
| `reply_suffix` | `CODEX_SESSIONS_REPLY_SUFFIX` | | added to every instruction |
| `exec_args` | `CODEX_SESSIONS_EXEC_ARGS` | | extra `codex exec` arguments, e.g. `["-m", "…"]` |

How a terminal is typed into is configured in [`terminals`](../terminals).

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

A client that could be two sessions, or a session that could be two clients, is never typed
into or ended: the pid would be a guess.

A client is paired with its thread by the answers it showed: it logs each one's time and size under
its pid, and the transcript has the same. Only a client that showed nothing yet is paired by when
it started. After `/resume` inside a client, the new thread is known once it has answered twice; after
`/new`, the client is nobody's until then.
