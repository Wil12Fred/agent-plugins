# An application channel: one keyed session per end user

Status: **implemented** (2026-12-09), amendments 1 to 3 included.
`agent_sessions.keyed` (profile keys and validation), `apps/gateway-chat` (the light engine,
several histories per key), `apps/app-channel` (none/live/dormant lifecycle, the four routes
and `resume`), `claude-sessions` `terminal = "headless"` with `converse` and `switch`
(`--json-schema`, stream-json), and `codex-sessions` `terminal = "headless"` with `converse`
and `switch` (`codex exec --json --output-schema`, then `codex exec resume <thread>`; read-only,
approvals never, no MCP server, no user configuration, an empty `cwd`; measured with
codex-cli 0.174.0 and replayed from a recorded run). Engines: `gateway-chat`, `claude`,
`codex`. Both amendments on models are implemented: `allow` / `default` / `[[models]]`
(`agent_sessions.keyed`), discovery cached 60 s (`agent_sessions.catalog`, each runtime's
`models`), `agent-sessions models [--engine] [--profile] [--json]`, `GET .../models`,
`"model"` on messages (`409 model_mismatch`, `404 unknown_model`) and on `resume` with
`null`. Codex's model list comes from `codex debug models` (a debug subcommand, the only
documented listing; the profile's own list is the fallback). Beyond this text: `resume` with `{"transcript": null}` leaves
no conversation current, so the next message starts a new one (otherwise a key could never
have a second transcript to switch back from). Not measured here: a real gateway and a real
`claude -p --resume` turn end to end through the channel (the tests use recorded fixtures and
fakes); `instances` bounds live sessions for both engines, and for `gateway-chat` therefore
concurrent turns as well.

## Why

`agent-sessions` already keeps named workers alive for a channel (the Slack
bridge): one profile, `instances`, a session per `<profile>-<suffix>`, engines
that run headless (`claude -p --output-format json`). An application with
its own end users - a study app's tutor chat is the first - needs the same
worker machinery with three differences:

1. **One session per end user**, keyed by an id the application gives; a user
   who never writes has no session.
2. **A lifecycle driven by the user's presence**: live while they are online
   and writing, archived when they go away or stop writing, resumed (same
   conversation) when they write again.
3. **Answers in a fixed format**: every answer validated against a JSON Schema
   the application owns, streamed to it.

The application owns its worker the way a project owns
`workers/<name>/{<name>.md, .settings.json, .mcp.json}` today; this channel
names no application.

## Profile keys (added to the existing profile table)

```toml
[profile.<name>]
engine = "claude"                  # as today
terminal = "headless"              # required for this channel
instances = 4                      # = the most LIVE sessions at once
keyed = true                       # one session per channel key
output_schema = "/path/<name>.schema.json"   # JSON Schema draft-07, required
archive_offline_after = "10m"      # owner-chosen defaults; required, no built-in value
archive_idle_after = "30m"
backend = "gateway:local"          # claude-sessions backend (claude-code | ollama | gateway:<p>)
instructions_file / settings / mcp_config / permission_mode / cwd   # as today
```

## States, per (profile, key)

| state | entered when | process |
|---|---|---|
| none | the key never sent a message | - |
| live | a message arrives | headless turns with `--resume <sid>`; counted against `instances` |
| dormant | offline for `archive_offline_after`, or online but no message for `archive_idle_after`, or evicted (the least recently written live session) when a new key needs a slot | no process; transcript kept; resumed on the next message |

Presence is reported by the application; the channel never guesses it.

## HTTP (loopback; bearer key; same framing as model-gateway contract v1)

| route | body / answer |
|---|---|
| `POST /v1/apps/<profile>/sessions/<key>/messages` | `{"text", "context"?}` -> SSE `start{session_id, resumed}`, `json.delta{partial}`, `done{output}` (validated), `error{code, message, retryable}` |
| `PUT /v1/apps/<profile>/presence/<key>` | `{"online": true}` -> `{"state"}`; the app calls it on its heartbeat |
| `GET /v1/apps/<profile>/sessions` | `[{key, state, last_message_at, last_seen_at}]` |
| `DELETE /v1/apps/<profile>/sessions/<key>` | forget: archive and drop the key's transcript link |

## Engine changes (claude-sessions)

- headless create/resume take `--json-schema <file>` and
  `--output-format stream-json --include-partial-messages`; the answer is the
  result's `structured_output` (absent = `schema_mismatch`).
- Measured first (spike, before building): whether `--json-schema` holds with a
  local model behind `backend = ollama | gateway:<p>` - the client implements
  it as a synthetic tool, so it depends on the model's tool use.

## Acceptance

1. Keys that never write create nothing; three writing keys create three
   sessions, at most `instances` live.
2. Offline and idle timers archive; the next message resumes the same
   conversation (the transcript id is unchanged).
3. Every `done.output` validates against `output_schema`; a forced mismatch
   yields `schema_mismatch`.
4. No application name in this package (namegate); the core of
   `agent-sessions` still names no engine.

## Amendment (2026-12-08, after the spike): the `gateway-chat` engine

Measured with a local 30B coder model behind Ollama: the coding agent's
`--json-schema` (a synthetic tool) produced a valid object in 1 of 2 runs (the
other exhausted 5 retries: `/citations: must be array`) in 44-69 s; the same
schema through `model-gateway` `/v1/chat`, where Ollama constrains decoding
with `format`, was valid in 5 of 5 on the first attempt, citations and
exercise ids all correct, 8-25 s, streaming `json.delta`.

So a keyed profile chooses its engine:

- `engine = "gateway-chat"` (new, light): no agent process. The session is the
  conversation the application sends with each message, as `history` (2026-12-13; the engine kept
  a copy of its own before); each message calls the gateway's `POST /v1/chat` with the profile's
  `instructions_file` as `system`, that history, and `output_schema`; the gateway's events are relayed
  unchanged. A conversation that goes on without its history is refused.
  Profile keys: `gateway_url`, `gateway_key_env`, `gateway_profile`. Live /
  dormant still apply; `instances`
  bounds concurrent turns rather than processes.
- `engine = "claude"`: as above, with `--json-schema`; recommended only with
  the vendor's models, where the schema is enforced.


Terminology (2026-12-08): a session that is not live is **dormant** (no process, resumable). "Archived" is reserved for the application's own notion - e.g. a read-only conversation the end user can only reopen by resuming it, which switches the key's session to that transcript and leaves the previous one dormant. The channel exposes `POST .../sessions/<key>/resume` with `{"transcript": "<id>"}` for that.

## Amendment (2026-12-08): several models per keyed profile

A keyed profile may list `[[profile.<name>.models]]` (`id`, `label`, `engine`,
engine keys) and `default`, instead of one `engine`. Each key's current
transcript records the model id it runs on.

- `GET /v1/apps/<profile>/models` -> `{"models": [{"id", "label", "engine",
  "available", "reason"}], "default"}`; availability comes from each engine's
  `requirements()`/`healthy()`.
- `POST /v1/apps/<profile>/sessions/<key>/messages` accepts an optional
  `"model"`; a key with no current transcript starts one on that model (else
  the default). A message naming a model different from the current
  transcript's is refused `409 model_mismatch` - switching is explicit:
- `POST /v1/apps/<profile>/sessions/<key>/resume` with `{"transcript": null,
  "model": "<id>"}` starts a new transcript on that model.
- `resume` to an earlier transcript uses that transcript's own model.

## Amendment 2 (owner, 2026-12-08): models are discovered, not hand-listed

> "agent-sessions must be able to list the currently allowed models, number
> them, and let us select."

- Every engine that can converse exposes `models()` -> `[{id, label,
  available, reason}]` discovered at run time (codex: what the installed CLI
  and the signed-in plan offer - find the CLI's documented way to list models;
  claude: its documented models/aliases; gateway-chat: the gateway's profiles
  from `GET /v1/health`). Results are cached briefly (60 s).
- `agent-sessions models [--engine E] [--json]` lists them all, numbered, as
  `engine:model` ids with availability; `agent-sessions models --profile P`
  lists only what that profile allows.
- A keyed profile declares `allow = ["codex:*", "gateway-chat:local", ...]`
  (glob patterns over `engine:model` ids) and `default = "<engine:model>"`
  instead of (or besides) an explicit `[[models]]` list; the explicit list
  stays valid for labels/overrides. `GET /v1/apps/<profile>/models` returns the
  discovered, allowed set.

## Amendment 3 (owner, 2026-12-08): the model's context, filled and whole

> "No veo qué modelo estoy usando ... el límite de la sesión y cuánto contexto
> hemos acumulado?"

- `GET /v1/apps/<profile>/models`: each row gains `context_window` - the most
  tokens the model holds at once as its engine runs it, or `null` when the
  engine cannot say. Engines' `models()` rows may carry it.
- A turn's `usage` event gains `context_tokens` (the size of the context the
  model held at the end of this turn: the last model call's input, cached input
  included, plus its output - never a sum over turns, since each turn sends the
  conversation again) and `context_window`, each when the engine knows it.
- **codex**: the window is `codex debug models`' `context_window` times its
  `effective_context_window_percent` - what Codex runs the model with, and what
  its transcripts report as `model_context_window` (measured, codex-cli
  0.174.0: 500000 at 95 % -> 475000, 272000 -> 258400, in every transcript on
  this machine). `turn.completed`'s `usage` is the thread's running total (the
  recorded resume says `input_tokens` 33513 after turns of 16743 and 16770), so
  `context_tokens` comes from the thread's transcript under `CODEX_HOME`: the
  last `token_count` event's `last_token_usage` (input + output) and its
  `model_context_window`, read once the process has ended. No transcript: the
  two keys are left out.
- **gateway-chat**: the window is the gateway's `/v1/health` profile
  `context_window` (model-gateway contract v1.2); `usage` is the gateway's, and
  a gateway older than v1.2 gets `context_tokens` = input + output (every turn
  sends the whole window).
- **claude** (measured, Claude Code 2.1.340, 2026-12-09): the stream-json
  `result` carries `modelUsage[<model>].contextWindow` (`claude-haiku-5-5`:
  1000000) and `maxOutputTokens`, but sums every call of the run in `usage` and
  the whole session in `modelUsage`; so `context_tokens` is the last call's
  `message_delta` `usage` (`input_tokens` + `cache_read_input_tokens` +
  `cache_creation_input_tokens` + `output_tokens`; the result's
  `usage.iterations[-1]` when there is none) and `context_window` that
  `contextWindow` (the init line's `model`). The client has no command that
  says a window before a turn, so a `claude:*` row's `context_window` is the
  last one a turn on that alias reported (vendor backend only, kept in the
  engine's memory as ollama's is), `null` before.

## Amendment 4 (2026-12-09): a model's category

`GET /v1/apps/<profile>/models` rows may carry `category` - `GPT`, `Claude` or
`Ollama (Local GPU)` - so an application can group its model picker. Each engine says its
own in its `models()` rows (`codex`: always; `claude`: by the backend in use) and the
session manager, which names no engine, passes it on. The key is left out when the engine
cannot tell (`gateway-chat`, a gateway backend): the application then groups it itself.

## Progress

- 2026-12-09 (feat/claude-context): claude engine context done.
  `claude_sessions.structured.context()` adds `context_tokens`/`context_window`
  to every turn's `usage`; `ClaudeRuntime.models()` rows carry `context_window`
  (last seen per alias, `null` before). Fixture
  `apps/claude-sessions/tests/fixtures/stream-json-resumed-turn.jsonl` (real
  resumed `haiku` turn, scrubbed); `make check` green. Live, worktree engine,
  two `haiku` turns: `context_tokens` 22258 then 22441, `context_window`
  1000000; `models()` haiku null -> 1000000. The running channel picks it up
  once this lands and it restarts.
