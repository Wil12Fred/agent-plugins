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

#### Choosing an engine by plan usage

A profile may choose an alternative only when a new process is launched. `limit` is the percent
of the default engine's highest plan window; at or above it, `alternative` is used when its own
fresh usage is below 100%:

```toml
[profile.agent-sessions]
engine = "claude"
limit = 80

[profile.agent-sessions.alternative]
engine = "codex"
model = "<model>"

[profile.agent-sessions.codex]
sandbox = "<sandbox>"
approval = "<approval>"
```

Usage comes from `limits_command` (default `plan-limits --json list`) and remains valid until each
window's `resets_at`; age alone does not make a reading stale. After reset, or when the command
fails, times out or is not found, the default remains the safe choice and the reason is shown in
`workers status` and the service log. An unknown alternative does not block a switch; only a
known alternative at 100% does. The command is run once per launch decision and may be an
absolute path.

A running worker is never moved. Before launching, the service inspects both engines and keeps
the one already running, even if the plan has changed. Each limited profile keeps one runtime
record per engine, while a record from before this feature belongs to the default engine, so
switching away and back resumes the corresponding conversation. A restriction the alternative
cannot carry leaves that profile on its default and is logged; `routes check` reports it as a
failed validation. Unknown keys in an alternative table are refused. Codex alternatives may
restrict one MCP server with `[profile.<name>.codex.mcp_servers.<server>]` and
`enabled_tools`/`disabled_tools`; these become `mcp_servers.<server>.*` launch overrides.

When a restriction is deliberately covered outside the alternative, list it as
`covered = ["key", ...]` in the alternative table. Every omitted key must be listed; stale
entries or entries the alternative already carries are errors. Status and the service log name
the covered keys when that alternative is selected. Codex with `approval = "never"` also needs
`mcp_servers.<name>.default_tools_approval_mode="approve"` in its config for every MCP server;
routes check warns when one is missing.

Liveness is decided in one place for every worker operation: while the named tmux session exists
and an engine process is running in it, that engine owns the worker, regardless of its current
action or plan limit. Status reports that live engine separately from the engine a later start
would choose. If liveness cannot be read, no other engine is launched and the operation reports
the uncertainty. An explicit restart engine may override this ownership.

A session of a profile with several is started only by its name — never by `workers start` alone
nor when the service comes up — and is counted however it is started. It is remembered once it
started, so `status`, `restart` and `doctor` know it; `workers forget --session <name>` drops one
that is not running. An enabled profile no route names is started by the service, and
`routes check` says so. A profile that routes name still has one session: several sharing
a route's threads are not implemented, and `instances` above 1 there is refused.

A **keyed** profile is a pool of sessions, one per key a channel gives (an application's user,
say), named `<profile>-<key>`; `instances` is how many may be live at once. No route names
it, the service never starts it and `workers start` refuses it: a channel that serves keys
(`app-channel`) starts a session on its key's first message, through the engine's `converse`,
and puts it to sleep (dormant: no process, resumable) on the timers below. Every answer is an object validated against the schema.

```toml
[profile.tutor]
engine = "<an engine whose runtime has converse>"
cwd = "/path/to/project"
instances = 4
keyed = true
output_schema = "/path/to/tutor.schema.json"   # draft-07, root "type": "object"
archive_offline_after = "10m"   # no presence for this long: archived
archive_idle_after = "30m"      # no message for this long: archived
# terminal = "headless"         # required when the engine has terminals
```

The three keys are required (there is no built-in timer); a file whose profiles are all
keyed needs no `[[route]]`. `agent_sessions.keyed` validates them.

**Sessions for an engine that has none.** `sessions_in = "<engine>"` keeps the conversations of an engine without
sessions of its own (a local model) as sessions of that one, and `answer_field` says which text of the answer is kept.
`sessions list` says each session's model and what it holds of the most it can (`2.3k / 65.5k`; `?`: its engine
does not say); `sessions history <id>` prints what was said: `user`, `assistant`, `agent` (another session, named in `from`) or `notice`.
`sessions inside <id>` lists its subagents and the commands it left in the background, and
`sessions inside <id> <one>` looks at one. A row's `parent` is the session that opened it, and
nothing is kept to know it: Codex says it of its subagents, and one that an agent opened with the `sessions` tool says it in its
own first message, in the transcript its engine keeps (`opener` too). One opened with a command, `sessions new` included, has none.

**Subsessions in the list.** A non-empty `parent` is the proof that a row is a subsession. The
Sessions app nests it under that parent and removes it from the main Active list and its count,
whether the parent is open or closed. When the parent is not in the returned rows, the child is
kept only in **Active and closed** and search, labelled `Opened by another session`; it is never
silently dropped. If no parent can be established, the row is an ordinary session. The source
currently named `opened_by.py` is the only persisted opener marker in this package; there is no
`openers.py` on `origin/main`.

We measured the local Codex state database before relying on any additional field. `threads.source`,
`originator` and `thread_source` distinguish clients in some cases (`cli`, `exec`, `codex-tui`,
`codex_exec`, `user`, `subagent`) but do not distinguish a `codex exec` started by a session from
one started by a person, a worker, or a tutoring-app chat. `thread_spawn_edges` and
`threads.attached_thread_parent_id` do identify a child: the observed 66 edges had 41 open and 25
closed. Therefore the engine's existing `parent` field is the contract; no new field is required
from `codex-sessions`.
`sessions models --engine <e> --cwd <folder>` lists what a session there can run on, this machine's own models included, and
which it gets when nobody chooses. `sessions skills --engine <e> --cwd <folder>` lists what a session there can be asked for by name, and what to type for it.
`sessions send --model <m>` lets a closed session go on with another model; an open one is refused and
takes it from `sessions switch <id> --model <m>`, which types it into its program. Both take `--effort`, and so does `sessions new`; `sessions models` lists each
model's efforts. A switch leaves the person's own default for new sessions as it was. `sessions folders` lists the folders Claude Code or Codex was told to trust, where `sessions new --cwd` starts one that waits at
no question. `sessions answer <id>` answers the form of questions an open Claude session shows (`needs.form` in `sessions watch --json`), read
from stdin as `{"id", "answers": [{"choices": [0], "text": ""}]}`. `sessions approve <id> --id <call> --allow|--deny` answers what an open Claude session asks permission for (`needs.permission` in `sessions watch --json` and in `sessions list`): `1` allows it this once, ESC refuses it, after looking again that the same prompt is open. `sessions mode <id> <manual|acceptEdits|plan|auto>` changes the permission mode of an open and idle Claude session in tmux or Konsole. `sessions events` follows every session as it changes, one JSON line each (`{change, sid, engine, row}`, `change` one of `message`, `status`, `opened`, `closed`, `changed`, and `resync` first and after a loss): from the kernel (inotify, and `pidfd_open` for a process that ends), else by looking every second; each engine says which of its folders to hear and what a change there means, and only what was said is a `message`, not an engine's own bookkeeping. `sessions watch <id>` follows what it is doing (the tools of its newest turn and what it says as it works), again at each
change; with `--json`, one object per line. A busy row of `sessions list --json` carries its last step as `doing`. `agent-sessions sessions open <id>` opens a saved session in a terminal (`--terminal` says which), on its own model.
`sessions list` shows 10 sessions per engine unless `--limit` says more; `--archived` lists the archived ones
instead, which `sessions unarchive <id>` brings back. `sessions rename <id> <name>` names one, in Claude Code or Codex too (an
open Claude session has `/rename` typed into its terminal); a worker's session, which is found by its name, is refused. `sessions delete <id>` deletes a closed or an archived
session for good, transcript included. With `--close`, `archive` and `delete` close an open session first. Like `archive`, both refuse a worker's own session, and an engine that
cannot do one says so. A compacted Claude session's history begins at its summary. `sessions send --plain` sends the words as they
are, without the directive about answering for a channel.

**Several models.** Instead of one `engine`, a keyed profile may offer models, each an
`engine:model` id; each transcript runs on one:

```toml
[profile.tutor]
allow = ["<engine>:*", "<other engine>:<model>"]   # globs over engine:model ids
default = "<engine>:<model>"                        # required: no built-in choice
# ...the keyed keys above, and every offered engine's launch keys (each takes its own)
[[profile.tutor.models]]                            # optional: labels and per-model keys
id = "<engine>:<model>"
label = "Shown to the user"
```

Which models there are is discovered at run time: an engine's runtime may have
`models(keys)` (and `model_key`, the launch key a model is given in); `agent_sessions.catalog`
asks it, keeps the answer 60 s, and numbers what it found:

```bash
agent-sessions models                  # every engine's, numbered, as engine:model, available or why not
agent-sessions models --engine <e>     # one engine's
agent-sessions models --profile tutor  # what that keyed profile offers now, its default marked
```

A model a profile names but its engine does not list (or cannot list now) is offered all the
same and says so.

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

### Workers of several projects

Each project keeps its workers in its own repository. `$XDG_CONFIG_HOME/agent-sessions/projects.toml`
(or `AGENT_SESSIONS_PROJECTS_FILE`) lists the checkouts, and their files are read in place, with
nothing to install or copy:

```toml
[shop]
path = "~/src/shop"                      # reads its workers/routes.toml

[library]
path = "~/src/library"
routes = ["workers/desk/profile.toml"]   # other files, relative to path
```

- A project's file is an ordinary routes file. `{project}` in any value is the checkout's path:
  `instructions_file = "{project}/workers/desk/desk.md"`.
- What is this machine's and not the project's completes it from here, so the repository names no
  machine's folder or address. Tables are joined, any other value is replaced, and it may only
  complete `mcp_servers`, `identify` and profiles the project declares, never its routes:

  ```toml
  [shop.machine.mcp_servers]
  chat = "http://127.0.0.1:8766/chat/mcp"

  [shop.machine.profile.clerk]
  plugin_dirs = ["/path/to/plugins/chat"]
  ```
- A profile, a route name or a channel belongs to one project: a second one is refused.
  `workspace_url` and `agents_dir` may be set by several only if they agree; a profile can name
  its agent by folder instead, `agent = "{project}/agents/<name>"`.
- `app = "<name>"` in a profile says which application its sessions work for. `sessions list` gives it
  with each row and takes `--app <name>`, so a face can tell them apart and filter by it. It is the
  project's own word: nothing here knows any application. A keyed profile's sessions are known by its
  `cwd`, so give it a folder of its own; another worker's by what was recorded when it started.
- A broken or missing project stops the load, naming it: skipped in silence, it would read like
  a project with no alerts. One project's mistake therefore keeps every listener from starting,
  so run `routes check` before a restart.
- Order: a `routes_file` set by name (option, environment, `config.toml`) alone; else the
  projects; else the default `routes.toml`. With projects, the default one is not read and
  `routes check` says so.

### What each client sees

`projects` in `config.toml` gives a client the projects whose sessions exist for it, by their names in the
index above. A client is a channel plugin, by its key, or a program that says its name:

```toml
projects = ["chat=shop", "chat=library", "phone=shop"]   # agent-sessions sessions --as phone list
```

- A session is a project's when it works in its folder or below it. Any other is answered as one that does not
  exist, whatever is asked: listed, read, written to, closed, or named as what opened another.
- A channel with no entry sees every session. A name given to `--as` with no entry is refused, and so is a
  project the index does not have. `project` alone, without a client, is for every one of them.
- A new session opens in `new_session_cwd`, or in the client's first project when that folder is not its own.
- **Workers.** One the service keeps (a route's, or the only one of its profile) is read and written to, never
  closed, archived, renamed or deleted by a client, nor given a command of its program (`/exit`, `!…`), but to
  compact it. This holds for every channel, with `projects` or without. One of several, started by name, is closed and archived
  when its work is done: that frees its place among `instances`, and its name; it is never deleted from here. `sessions list` says both with
  each row: `worker`, and what `can` be done.
- **Starting one.** `Sessions.startable()` lists the profiles a client may start: several `instances`, no route,
  not keyed, in its projects. Each gets `<profile>-<four at random>`, as `workers start --profile` does without
  `--session`. No other session can be given a worker's name.

### A channel plugin with several channels

A channel plugin may stand for several (`several()`, in `agent_sessions.ports`), each keyed
`<plugin>:<name>`. Then a route says which one it goes through, `via = "<plugin>:<name>"`: without it two would
answer the same message, so it is refused. Each may say for itself who uses it and where, which wins over
`allowed_users`, `control_channels` and `mention_user`; there, an empty list is nobody.

## Profiles that run an agent

A `[profile.<name>]` with `agent = "<name or absolute folder>"` runs that agent profile on
whichever engine starts it; a name is looked up under the routes file's `agents_dir`. The
routes file's `[mcp_servers]` maps capabilities to servers for every profile, and a profile's
own `mcp_servers` table overrides entries. An engine that takes no agent refuses the profile
rather than starting it as a plain session. Design: `specs/agents-and-workers/README.md`.

## The item tools (MCP)

The `session-item-ledger` MCP server offers `item_get` and `item_set`. `agent-sessions mcp`
serves them over stdio (extra `mcp`), and `mcp-hub` serves them at `/items/mcp` (entry point
`items`). They apply the same rule as `items set`
(`agent_sessions.items.record`), so a session handed an item does not need the command's
absolute path. The [`agent-sessions` plugin](../../plugins/agent-sessions) connects to them.

## Sessions talking to sessions (MCP)

`mcp-hub` serves five tools at `/sessions/mcp` (entry point `sessions`):

| Tool | Does |
|---|---|
| `agents_list` | the agents the caller may talk to, running or not: description, capabilities, skills, live sessions, the profiles that can start one |
| `sessions_list` | their live sessions: busy or idle, since when, title |
| `session_last` | one's last answer, without writing to it |
| `session_send` | a message marked as another agent's; the answer waited for (120 s, at most 300), or with `wait_seconds = 0` typed back into the caller when it comes |
| `session_start` | a new `<profile>-<suffix>` session of an agent through a profile that runs it, with a task; the profile's `instances` applies (`workers start` does it). For a session opened by hand: one of any `engine`, in a `project` that engine trusts |

- **Who may talk to whom** is the caller's agent's `talks_to` (agent names, or `"*"`) in its
  `agent.toml`. A session the session manager started runs its profile's agent, as its own
  record says; any other is judged by its name against `agents_dir`. A session with no agent
  is never listed.
- **Who is calling** is proven, not stated: the routes file lists capabilities under
  `identify`, and at launch each of their servers gets an `X-Agent-Session` header with the
  session's name signed by a key kept beside the state file (`caller.key`, mode 0600). Without
  one, the caller is the session whose own process holds the connection, as the kernel says
  (`agent_sessions.peer`; Linux, same machine), and for Codex the thread it names in the call. A
  worker recognised so keeps its `talks_to`. Neither: no caller, which may list and read agents'
  sessions but never write or start.
- **A session opened by hand**, in any engine, may list, read and write to every live session,
  workers included, and start up to three at a time; one that another session started may start
  none. Subagents and the conversations of an application's users are not shown to it.
- **What arrives** is marked as another agent's words, not the user's, and says it approves
  nothing; the `agent-sessions` plugin connects these tools in Claude Code and
  Codex, and its `talking-to-other-sessions` skill covers both sides.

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
