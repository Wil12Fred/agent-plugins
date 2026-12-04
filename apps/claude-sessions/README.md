# claude-sessions

Find, drive and supervise [Claude Code](https://claude.com/claude-code) sessions: a CLI, a
library, and two plugins for a session manager. It needs no session manager to be useful.

```bash
claude-sessions list                                   # live and closed sessions
claude-sessions last 1a2b3c4d                          # its last answer; runs nothing
claude-sessions send 1a2b3c4d "run the tests" --confirm-prod-write
claude-sessions new --headless --name repo-summary "summarise this repo" --confirm-prod-write
```

A live session is typed into through its terminal (tmux, Konsole, VS Code); a closed one is
resumed with `claude --resume` from its own directory. Ids are full or a unique prefix.

| Command | |
|---|---|
| `list` `last` | read transcripts and `claude agents` |
| `send` `stop` `close` `archive` `new` | writes: refuse without `--confirm-prod-write`, rehearse with `--dry-run` |
| `health` | does Claude Code answer; which programs are missing |
| `remote-control check` | are named sessions reachable from claude.ai; exits 1 if not |
| `worker status\|ensure\|send\|restart\|doctor` | supervise named workers (below) |
| `config show\|example` | every value and its source; a template |
| `scratch-clean <path>` | delete inside the calling session's own scratchpad only (for a session denied `rm`); a write. Only the `<project>/<session id>/scratchpad` layout can be attributed; a scratchpad under `s/<number>/` is refused |

`--json` (before the command) prints exactly one envelope. Exit codes: 1 not done, 2
configuration, 4 not found, 5 refused by the write guard, 7 bad input.

## Workers

A worker is a named session kept ready to receive prompts, in one permission mode. Declare
it in `~/.config/claude-sessions/config.toml`:

```toml
[[worker]]
session = "my-worker"          # also its tmux session name
cwd = "/path/to/project"
permission_mode = "dontAsk"
setting_sources = "project"
```

```bash
claude-sessions worker status                                  # what the next delivery would do
claude-sessions worker ensure --confirm-prod-write             # start it if it is not running
claude-sessions worker send "do X" --wait 60 --confirm-prod-write
tmux attach -t my-worker                                       # watch it (Ctrl-b d to leave)
```

What it guarantees, each measured the hard way and documented where it is enforced:

* only the recorded session, in the tmux session of that name, is ever typed into or killed;
  a namesake is a **conflict** and left alone; the worker is the *process* that was launched, so
  `/clear` in its pane is followed, and `worker restart --fresh` starts an empty conversation;
* before every delivery the live mode is read from the pane; a worker someone moved with
  Shift+Tab is relaunched in its mode, resuming the same conversation (never mid-turn);
* with a permission prompt or menu open, nothing is typed: the delivery is **busy**;
* it does not inherit the Claude session that launched it (`worker doctor` checks).

There is no queue here: a prompt that could not be delivered is reported (exit 1) and is the
caller's again. `claude-sessions config example` lists every worker key.

## Configuration

Command-line option → environment → `$XDG_CONFIG_HOME/claude-sessions/config.toml` (or the
file `CLAUDE_SESSIONS_CONFIG` names) → default. Each key's variable is
`CLAUDE_SESSIONS_<KEY>`; older names still work and `config show` reports them as deprecated.

| Key | Default | Older name |
|---|---|---|
| `claude_binary` | `claude` | `CLAUDE_BIN` |
| `claude_home` | `~/.claude` | `CLAUDE_HOME` |
| `agents_timeout` `resume_timeout` `answer_wait` | 30, 900, 180 s | resume: see `legacy.py` |
| `archived_sessions` | `$XDG_STATE_HOME/claude-sessions/archived_sessions.json` | `legacy.py`; the earlier file is still read |
| `archive_dir` | `~/.claude/archived-sessions` | `legacy.py` |
| `permission_mode` `model` `terminal` | `auto`, Claude's own, `auto` | terminal: `NEW_SESSION_TERMINAL` |
| `backend` `worker_model` | `claude-code`, none | `AGENT_BACKEND`, `AGENT_MODEL` |
| `ollama_url` `ollama_token` `ollama_context` | local Ollama | `AGENT_OLLAMA_BASE_URL`, `AGENT_OLLAMA_AUTH_TOKEN`, `OLLAMA_CONTEXT_LENGTH` |
| `launch_timeout` `launch_grace` `discovery_wait` | 60, 20, 5 s | |
| `workers_state` | `$XDG_STATE_HOME/claude-sessions/workers.json` | |

## Library and plugins

| Module | Does |
|---|---|
| `sessions` | one name for `paths`, `transcripts`, `live`, `archive`, `delivery`, `listing` |
| `runtime` | `RUNTIME`: deliver / ensure / inspect / restart / doctor (`agent_sessions.workers`) |
| `engine` | `ENGINE`: an agent a session manager can talk to (`agent_sessions.engines`) |
| `workerspec`, `worker`, `tmuxworker`, `restart`, `cleanenv`, `doctor` | what `RUNTIME` is made of |
| `scratch` | the guards of `scratch-clean`: own session id, inside its scratchpad, links never followed |
| `backend` | which model/provider a worker runs on |
| `remotecontrol` | is a named session reachable from claude.ai |

Depends on `opscore` and `terminals` only. `pytest -m integration` installs it alone in a
clean venv and supervises a worker with a fake `claude`.
