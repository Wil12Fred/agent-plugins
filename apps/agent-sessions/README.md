# agent-sessions

Conversation channels, agent engines and worker sessions behind one policy. It names none of
them: each is a plugin found by entry point, and the session manager starts, and says what is
missing, with none installed.

It is the one place workers are declared and started: an engine package only supplies the
runtime that knows how to launch and supervise its own sessions. A worker is declared once, as a
**profile** in `routes.toml`, and routes name it:

```toml
[profile.support-worker]     # its session is named after it
engine = "claude"            # the runtime that starts it (codex, …)
cwd = "/path/to/project"
instances = 1                # live sessions it may have: one, for now
# …and that runtime's own keys

[[route]]
name = "critical"
worker_profile = "support-worker"   # not `profile`: a runtime may use that key itself
# channels, trigger, instructions…
```

A route that declares its worker itself (`session`, `cwd`, `worker`…) is a profile of one, named
after its session; half of each is refused. `workers status` says the profile of each session.

A profile no route names is a worker too. With `enabled = false` the service neither starts it
nor looks at it when it comes up; it is started by name, and may have several sessions at once:

```toml
[profile.tech]               # no route names it
engine = "claude"
cwd = "/path/to/project"
enabled = false              # only when asked for
instances = 4                # up to four running at once, each named tech-<more>
```

```bash
agent-sessions workers start --profile tech --session tech-T-101 --confirm-prod-write
```

A profile may be started on more than one engine: each engine's launch keys go in a table of
its own, and the keys at the top are its own `engine`'s (routes always use that one):

```toml
[profile.tech.<other-engine>]
# that engine's launch keys
```

```bash
agent-sessions workers start --profile tech --session tech-T-101 --engine <other-engine> --confirm-prod-write
```

The state file remembers the engine a session runs on, so a later `start`, `status`, `restart`
and `doctor` use the same one; moving a running session to another engine is refused.

A session of a profile with several is started only by its name — never by `workers start` alone
nor when the service comes up — and is counted however it is started. It is remembered once it
started, so `status`, `restart` and `doctor` know it; `workers forget --session <name>` drops one
that is not running. An enabled profile no route names is started by the service, and
`routes check` says so. A profile that routes name still has one session: several sharing
a route's threads are not implemented, and `instances` above 1 there is refused.

```bash
agent-sessions plugins                       # what is installed, and why one is not in use
agent-sessions serve --dry-run               # everything serve would check, without connecting
agent-sessions serve --confirm-prod-write    # the service
agent-sessions sessions list --live
agent-sessions items set C0123ABC:1700000000.000100 --status done
agent-sessions routes check --workers
agent-sessions workers start --confirm-prod-write   # start every worker that is not running
agent-sessions workers status                # what the next hand-over would do to each
agent-sessions config show                   # every value and where it came from
```

## Plugins

| Entry-point group | Port | What it is |
|---|---|---|
| `agent_sessions.engines` | `agent_sessions.ports.Engine` | an agent you can talk to |
| `agent_sessions.workers` | `agent_sessions.ports.WorkerRuntime` | a named session kept alive to receive work |
| `agent_sessions.channels` | `agent_sessions.ports.Channel` | a conversation service |

A plugin is an **instance** and imports nothing from here. Run the contract in its own tests:

```python
from agent_sessions.testing import check_channel, check_engine, check_worker
```

One that fails to load is logged and skipped, and tried again on `Registry.reload()`.
`engines`, `workers` and `channels` in the configuration enable plugins by entry-point name, in
that order; empty means all installed.

## What happens to a message

`agent_sessions.conversation.handle` is the whole policy, and its docstring gives the order of the
guards. A message in a channel a **route** claims belongs to the route; in the control channel a
reply goes to its thread's session and a top-level message opens one. The differences between
channels are data on `Message` (`kind`, `trusted`, `thread_owned`, `plain`, `email`), never a
channel's name.

What a plugin says is rendered in `language` (its own `texts`, by the code each sentence
carries), and `[messages]` replaces any of them: `"engine.code" = "..."`. An agent's answer is
never touched.

An answer that takes longer than the wait is followed: the message that says so is edited with each
thing the session says (`follow_seconds`, up to `follow_limit`), and the answer is a new message. It
needs an engine with `turn`; what is followed is in memory, so a restart of the service ends it.

A worker that waits for a person (a dialog left open) is announced in the control channel once
per episode, saying what is queued, and again only when more queues, at growing intervals; the
drainer delivers it when it clears. A conflict waits too, and is told. Only what a runtime *answers* as an error drops
its queue: one that raises is asked again, at growing intervals. A state file that cannot be
written is said once, and memory is the authority until it can.

## Configuration

Option, then environment, then `$XDG_CONFIG_HOME/agent-sessions/config.toml` (or `AGENT_SESSIONS_CONFIG`),
then the default. `agent-sessions config example` prints every key. `[messages]` replaces any sentence
in `agent_sessions.texts`. Names from before this package existed are aliases and `config show` says
what replaces each; the ids they hold are the `slack` plugin's only (`plugin=id` says the same
under the current names). With several worker runtimes installed, a route that names none uses
`default_worker`, else the first by name, and `routes check` says so. The ledger, the queue and
`routes.toml` are read where they always were.

## Profiles that run an agent

A `[profile.<name>]` with `agent = "<name or absolute folder>"` runs that agent profile on
whichever engine starts it; a name is looked up under the routes file's `agents_dir`. The
routes file's `[mcp_servers]` maps capabilities to servers for every profile, and a profile's
own `mcp_servers` table overrides entries. An engine that takes no agent refuses the profile
rather than starting it as a plain session. Design: `specs/agents-and-workers/README.md`.

## The item tools (MCP)

`agent-sessions mcp` serves `item_get` and `item_set` over stdio (extra `mcp`), and `mcp-hub`
serves them at `/items/mcp` (entry point `items`). They apply the same rule as `items set`
(`agent_sessions.items.record`), so a session handed an item does not need the command's
absolute path. The [`agent-sessions` plugin](../../plugins/agent-sessions) connects to them.

## Sessions talking to sessions (MCP)

`mcp-hub` serves `sessions_list`, `session_last` and `session_send` at `/sessions/mcp` (entry
point `sessions`): one session finds the live sessions it may talk to, reads one's last answer,
or gives it a message signed with its own name and waits for the reply (120 s by default,
300 at most; past that, `session_last` reads it later).

- **Who may talk to whom** is the caller's agent's `talks_to` (agent names, or `"*"`) in its
  `agent.toml`. A session's agent is its profile's `agent`, or the `agents_dir` agent it is
  named after (`<agent>` or `<agent>-<more>`). A session with no agent is never listed.
- **Who is calling** is proven, not stated: the routes file lists capabilities under
  `identify`, and at launch each of their servers gets an `X-Agent-Session` header with the
  session's name signed by a key kept beside the state file (`caller.key`, mode 0600). A
  missing or forged header is no caller.
- **No caller** (a session opened by hand) may list and read every agent's sessions, and write
  to none.

```toml
# routes.toml
agents_dir = "/path/to/agents"
identify = ["sessions"]
[mcp_servers]
sessions = "http://127.0.0.1:8766/sessions/mcp"

# agents/front/agent.toml
talks_to = ["tech", "reviewer"]
```

Design: `specs/sessions-talking/README.md`.

## Using it from another package

`agent_sessions.core.build(options)` wires everything and starts nothing. `agent_sessions.service.serve(core)`
runs it. A channel's own surface (buttons, slash commands) calls `core.sessions`.
