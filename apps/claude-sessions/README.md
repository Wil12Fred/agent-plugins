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
| `send` `stop` `close` `archive` `unarchive` `delete` `new` | writes: refuse without `--confirm-prod-write`, rehearse with `--dry-run` |
| `health` | does Claude Code answer; which programs are missing |
| `remote-control check` | are named sessions reachable from claude.ai; exits 1 if not |
| `config show\|example` | every value and its source; a template |
| `scratch-clean <path>` | delete inside the calling session's own scratchpad only (for a session denied `rm`); a write. Only the `<project>/<session id>/scratchpad` layout can be attributed; a scratchpad under `s/<number>/` is refused |

Claude Code has no command to read, archive, bring back or delete a saved session. The vendor's Agent SDK has a
function for each, in JavaScript, so those four need Node 18 and that package, pinned in `src/claude_sessions/node` and
installed by `make sync`. Without it everything else works, and they say how to install it.

- **archive** is a mark of Claude Code's own: the transcript stays, and writing to the session takes the mark
  off. It does not keep the transcript from Claude Code's own cleaning (`cleanupPeriodDays`, 30 days by default).
- **delete** removes the transcript and its subagents'. What was typed stays in Claude Code's `history.jsonl`, and
  the copies of edited files in `file-history`, until it cleans them up.
- What was archived before this is compressed in `archive_dir` and stays out of the listings. `unarchive` says
  where the copy is.

**Conversations held elsewhere** (`claude_sessions.noted`). A model asked directly, over HTTP, keeps no session. The
runtime's `note` writes its conversation as one of Claude Code's, so that it is listed, read, archived and deleted
like the others. With them go the tokens the model
counted and its limit, which Claude Code shows as the context in use. The format is Claude Code's own and is
documented for nobody to write: `make integration` asks the
installed one whether it still goes on from it, and only looking depends on it. The engine's `open` resumes any
saved session in a terminal, on the model it ran on (one that Ollama serves included). One of these is opened as a
**copy**, with no tools: whoever holds the conversation goes on adding to the original.

`--json` (before the command) prints exactly one envelope. Exit codes: 1 not done, 2
configuration, 4 not found, 5 refused by the write guard, 7 bad input.

## Workers

A worker is a named session kept alive to receive work. This tool does not declare or start
workers: the session manager ([`agent-sessions`](../agent-sessions)) reads them from its own
configuration and starts, supervises and restarts them through this package's
`agent_sessions.workers` plugin (`runtime`). What a Claude worker guarantees is documented
where it is enforced (`runtime`, `tmuxworker`, `restart`, `cleanenv`):

* only the recorded session, in the tmux session of that name, is ever typed into or killed;
  a namesake is a **conflict** and left alone; the worker is the *process* that was launched, so
  `/clear` in its pane is followed, and a fresh restart starts an empty conversation;
* before every delivery the live mode is read from the pane; a worker someone moved with
  Shift+Tab is relaunched in its mode, resuming the same conversation (never mid-turn);
* with a permission prompt or menu open, nothing is typed: the delivery is **busy**;
* it does not inherit the Claude session that launched it (the runtime's `doctor` checks).

A single session with the same arguments is still started here, with `new`:

```bash
claude-sessions new --name my-worker --cwd /path/to/project --terminal tmux \
  --permission-mode dontAsk --settings /path/to/settings.json \
  --mcp-config /path/to/mcp.json --setting-sources project --confirm-prod-write
```

In tmux a session is named after `--name`, as given; without it, `claude-<first 8 characters of
its id>`, both for `new` and for `open`, and `where` is the `tmux attach -t <name>` that reaches it.
A Konsole or VS Code window keeps the readable title `claude <id8>`.

The launcher turns off Claude Artifacts for Qwen sessions. For a Qwen gateway profile,
it also passes the effective context window when the gateway reports it. Ollama can
report that window while the model is loaded.

*Open proposal, not built:* names that say what runs in them, such as
`{model}-{agent}-{number}`, to be decided.

### A headless worker: one keyed session

**What still runs in it** (`inside.running`). A live row carries `running`: `{agents, commands}`,
how many of its subagents and background commands go on, or `null` when none does or it is closed.
Only what its transcript says since its process began is read, found by halving the file on its
timestamps: ten live sessions took 1.06 s to read whole and take 0.16 s so (measured on
2026-12-24), which is what the list pays for it.

**Its title** (`transcripts.ai_title`) is the last `ai-title` record, read back from the end of
the transcript: 110 titles took 0.5 s to read whole and take 0.12 s so (measured on 2026-12-26),
nearly all of it the transcripts that have none, which are still read through.

**What a session needs of a person** (`live.needs`). A row, and `activity`, carry `needs`:
`{kind, text, since, open}`, or `null` when nothing is known to be needed. `kind` is `permission`,
`answer` or `dialog`; `text` is known only for a background session; `open` says that a prompt is on
the screen. Then `dispatch`, a rename and a change of model refuse (`claude.prompt_open`): what is
typed would answer the prompt, and the Enter could approve it.

When what is open is a form of questions, `activity` adds `needs.form`: `{id, questions: [{header,
question, multi, options: [{label, description}]}]}`. `forms.answer` answers it with keys in the
terminal, and calls it answered only once the transcript says so. A menu Claude Code draws itself
(a model switch, how to resume a long session: any numbered menu ending in "enter to select" or
"enter to confirm") is in no transcript: it is read off the session's screen and given as a form of
one question, `id` `menu-…`, its row for one's own words (when it has one) as the form's `other:
true` and the row its cursor is on as `at`; it is answered with the same keys, and taken once it is
gone from the screen. A form with previews has none: it is answered in the terminal.

When it is a permission prompt (`waitingFor: "permission prompt"`), `activity` and the listing add
`needs.permission: {id, tool, text}`: the last call of the transcript that has no result, which
Claude Code writes before it asks (measured on 2.1.358), though not always: an `Edit` outside the
session's folder was asked before its call was written. Then the question on its screen is offered
(`tool` guessed from its words, `id` made of them). `permissions.answer` allows it this once
with the key `1`, with no Enter, or refuses it with ESC, after looking again that the same prompt
is open and, where the screen can be read, that its first option allows. Only those two: the other
options change from case to case. A sandbox or worker request was not measured and is left alone. The questions come from a hook of
the [`agent-sessions` plugin](../../plugins/agent-sessions#questions-answered-from-elsewhere);
without it, from the transcript, where Claude Code often writes them too late.

**The permission mode** (`modes`). `activity` of an open session carries `mode: {now, offered, why?}`. In
tmux and Konsole it is read from the footer and can be changed with Shift+Tab, read back after each
key. A VS Code terminal cannot be read: there `now` is the mode of the last prompt, and nothing is
offered, with the reason in `why`. "Don't ask" and "bypass permissions" are told, and never offered.

`terminal = "headless"` is a worker with no process between turns, for a **keyed** profile of
the session manager (one session per key a channel gives). The runtime's `converse` runs each
message as one `claude -p` with `--json-schema '<the profile's schema>'` and `--output-format
stream-json --include-partial-messages --verbose`: a new session with an id chosen up front
(`--session-id`), or `--resume` of the recorded one. The answer is the result's
`structured_output` (absent: `schema_mismatch`); the `StructuredOutput` tool input is relayed
as `json.delta` while it streams (`structured`, measured on 2.1.340). `backend =
"claude-code" | "gateway:<profile>"` sets that child's backend alone; it is refused on a tmux or
background worker. The schema is enforced with the vendor's models; with another model it
depends on its tool use, so the channel validates every answer again. Handing a headless
worker a route's prompt is refused. `model` (headless only) is its `--model`; `models()`
offers the aliases the client documents (`sonnet`, `opus`, `haiku`), available when `claude`
is installed: the client has no command that lists an account's models. A turn's `usage` carries
`context_tokens` (the last model call's input + cache read + cache creation + output, from its
`message_delta`; the result's `usage` sums the run and `modelUsage` the session) and
`context_window` (the result's `modelUsage[<model>].contextWindow`, e.g. 1000000 for `haiku`);
a `models()` row's `context_window` is the last one a turn on that alias reported on the
vendor's backend, `null` before (the client says it only in a turn's result).

### Running a worker as an agent

`agent = "<absolute folder>"` runs the worker as that agent profile (`opscore.agentprofile`):
it is passed as `claude --agents '<JSON>' --agent <name>`, nothing is written into
`.claude/agents`. `mcp_servers = { <capability> = <url> }` maps the profile's capabilities.
A `settings.json` in the agent's folder is passed as `--settings` (the agent's permission
rules) unless the worker names its own `settings`.
Measured on 2.1.337: the session applies the profile's prompt, inline MCP servers (kept under
`--strict-mcp-config`), hooks and tools, and **ignores its permission mode** — the worker's
`permission_mode` is always the one passed. An edited profile relaunches the worker.

## Configuration

Command-line option → environment → `$XDG_CONFIG_HOME/claude-sessions/config.toml` (or the
file `CLAUDE_SESSIONS_CONFIG` names) → default. Each key's variable is
`CLAUDE_SESSIONS_<KEY>`; older names still work and `config show` reports them as deprecated.

| Key | Default | Older name |
|---|---|---|
| `claude_binary` | `claude` | `CLAUDE_BIN` |
| `claude_home` | `~/.claude` | `CLAUDE_HOME` |
| `agents_timeout` `resume_timeout` `answer_wait` | 30, 900, 180 s | resume: see `legacy.py` |
| `node_binary` | `node` | for archiving, bringing back and deleting |
| `archived_sessions` | `$XDG_STATE_HOME/claude-sessions/archived_sessions.json` | `legacy.py`; only read: what was archived before Claude Code could |
| `archive_dir` | `~/.claude/archived-sessions` | `legacy.py`; only read: the compressed copies of those |
| `permission_mode` `model` `terminal` | `auto`, Claude's own, `auto` | terminal: `NEW_SESSION_TERMINAL` |
| `backend` `worker_model` | `claude-code`, none | `AGENT_BACKEND`, `AGENT_MODEL` |
| `ollama_url` `ollama_token` `ollama_context` | local Ollama | `AGENT_OLLAMA_BASE_URL`, `AGENT_OLLAMA_AUTH_TOKEN`, `OLLAMA_CONTEXT_LENGTH` |
| `gateway_url` `gateway_key_env` | none, `MODEL_GATEWAY_KEY` | for `backend = gateway:<profile>` and `new --backend gateway:<profile>`: the child (only) gets the profile's base URL, the key as bearer token, an empty API key, the three tier models, and for models the client was not built for the switches that turn off experimental betas, adaptive thinking and structured outputs (`specs/model-gateway`) |
| `launch_timeout` `discovery_wait` | 60, 5 s | |

## Library and plugins

| Module | Does |
|---|---|
| `noted` | a conversation held elsewhere, kept as a session |
| `sessions` | one name for `paths`, `transcripts`, `live`, `archive`, `delivery`, `listing` |
| `runtime` | `RUNTIME`: deliver / ensure / inspect / restart / doctor / converse (`agent_sessions.workers`) |
| `structured` | a headless keyed turn's stream-json read as `start`, `activity` (thinking, a tool's call, writing), `json.delta`, `usage` |
| `engine` | `ENGINE`: an agent a session manager can talk to (`agent_sessions.engines`) |
| `workerspec`, `worker`, `tmuxworker`, `restart`, `cleanenv`, `doctor` | what `RUNTIME` is made of |
| `scratch` | the guards of `scratch-clean`: own session id, inside its scratchpad, links never followed |
| `backend` | which model/provider a worker runs on |
| `remotecontrol` | is a named session reachable from claude.ai |

Depends on `opscore` and `terminals` only. `pytest -m integration` installs it alone in a
clean venv and starts a session with a fake `claude`, checking every argument reaches it.
