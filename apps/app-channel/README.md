# app-channel

An application's end users as a channel of the session manager (`specs/app-channel`): **one
keyed session per user**, live while they write, dormant when they go away or stop writing,
resumed (same conversation) when they write again, and every answer an object validated
against a JSON Schema the application owns, streamed to it.

It names no application and no engine. The sessions are those of the **keyed profiles** of
the session manager's routes file; who answers is the profile's `engine`, found by entry point
(`agent_sessions.workers`), through its runtime's `converse`. Three engines can:

- `gateway-chat` (package `gateway-chat`): no agent process and no memory; each turn is one
  `POST /v1/chat` to a model gateway, with the history the application sends, which constrains the answer
  to the schema. Measured the reliable choice with a local model.
- `claude` (package `claude-sessions`, `terminal = "headless"`): each turn one `claude -p`
  with `--json-schema`, created or `--resume`d. Recommended with the vendor's own models only,
  where the schema is enforced.
- `codex` (package `codex-sessions`, `terminal = "headless"`): each turn one `codex exec
  --json --output-schema` (the official CLI, signed in as its owner), the next ones `codex exec
  resume <thread>`; read-only sandbox, approvals never, no MCP server, no user configuration,
  run in an empty folder. The CLI enforces the schema in strict mode
  (`additionalProperties: false` and every property required in every object).

A profile may also offer **several models** across these engines (`allow`, `default`,
`[[models]]`; `engine:model` ids, discovered at run time): see *Models* below.

It is not an `agent_sessions.channels` plugin: that port is a conversation service with
threads to post to. This one answers HTTP requests, so it is a product of its own that reads
the same routes file and finds the same engines.

```bash
app-channel serve --port N [--profile P]   # refuses without a port, a key, or off loopback
app-channel sessions P                     # every key of a keyed profile, timers applied
app-channel config show | example
```

## A keyed profile (in the session manager's routes file)

```toml
[profile.tutor]
engine = "gateway-chat"
cwd = "/srv/tutor"
instances = 4                       # the most LIVE sessions at once
keyed = true
output_schema = "/srv/tutor/tutor.schema.json"   # draft-07, root an object; required
archive_offline_after = "10m"       # required: no built-in value
archive_idle_after = "30m"          # required: no built-in value
instructions_file = "/srv/tutor/tutor.md"
gateway_url = "http://127.0.0.1:8787"
gateway_key_env = "MODEL_GATEWAY_KEY"
gateway_profile = "local"
```

With `engine = "claude"`: `terminal = "headless"` (required) and that engine's keys
(`instructions_file`, `settings`, `mcp_config`, `permission_mode`, `model`, `backend =
"claude-code" | "gateway:<profile>"`). A routes file whose profiles are all keyed needs no
`[[route]]`. A keyed profile is never started by the service, a route or `workers start`.

A tutor on `codex` (its `cwd` an empty folder of its own, outside any repository; anything
wider than a read-only sandbox is refused):

```toml
[profile.tutor]
engine = "codex"
terminal = "headless"
cwd = "/srv/tutor/codex-cwd"
instances = 4
keyed = true
output_schema = "/srv/tutor/tutor.schema.json"   # strict: additionalProperties false, all required
archive_offline_after = "10m"
archive_idle_after = "30m"
instructions_file = "/srv/tutor/tutor.md"        # developer instructions of every turn
model = "<a model `agent-sessions models --engine codex` lists>"   # optional
```

### Sessions you can go into

A local model has no sessions: nothing shows what was said to it. A profile may have them kept as another
engine's, beside those of the engines that have their own:

```toml
sessions_in = "claude"     # an engine that can: its runtime has `note`
answer_field = "reply"     # the text field of the answer kept as what was said; unset: all of it
```

The answer is the same, and as fast. Each conversation becomes a session with the id that `start` carried, on the
model that answered, there as soon as the answer begins: `agent-sessions sessions list`, `last`, `archive` and
`open` take it like any other. It is for looking: the model is still told what the application sends in `history`,
and a failure to keep it is only logged. Deleting the key deletes it.

These are the users' own words, in the operator's folder for that engine, for as long as that engine keeps its
sessions (Claude Code: 30 days by default).

## Models

A keyed profile offers one model (`<engine>:<its model key's value, or "default">`) or, with
`allow` / `default` / `[[models]]` instead of `engine`, several:

```toml
[profile.tutor]
allow = ["codex:*", "gateway-chat:local"]   # globs over engine:model ids
default = "codex:<model>"                   # required
terminal = "headless"                       # for the engines that have terminals
cwd = "/srv/tutor/codex-cwd"                # shared keys go to every engine that takes them
gateway_url = "http://127.0.0.1:8787"
gateway_key_env = "MODEL_GATEWAY_KEY"
instructions_file = "/srv/tutor/tutor.md"
# ...keyed, output_schema, the timers
[[profile.tutor.models]]                    # optional: labels, per-model launch keys
id = "gateway-chat:local"
label = "Local model"
```

Which models there are is asked of each engine at run time and kept a minute (`agent-sessions
models --profile tutor` lists them numbered). Each transcript records the model it runs on: a
key with no current transcript starts one on the message's `model`, else the one `resume`
chose, else `default`; a message naming another model than its current transcript's is refused
`409 model_mismatch`; `resume {"transcript": null, "model"}` starts the next transcript on that
model; resuming an earlier transcript resumes it on its own model. Each engine's record is
kept apart, so a key can go back and forth between models.

Durations: `"45s"`, `"10m"`, `"2h"`, `"1d"` or seconds. Keys: letters, digits, `-`, `_`, at
most 128; the session of key `k` in profile `p` is `p-k`.

## States, per (profile, key)

| state | entered when |
|---|---|
| none | the key never sent a message: nothing is stored |
| live | a message arrives; counted against `instances` |
| dormant | no presence for `archive_offline_after`, or no message for `archive_idle_after`, or evicted: the least recently written live session, when another key needs a slot |

Presence is the application's to report; the channel only notices that its heartbeat
stopped. A session mid-turn is never put to sleep or evicted; one key has one turn at a time
(`409 busy`); when every live session is mid-turn a new key is refused (`429 capacity`,
retryable). Going dormant stops nothing (no engine keeps a process between turns) and keeps the
conversation: the next message resumes it, `start.resumed` is true and the session id is
unchanged. "Dormant" is this channel's word for a session that is not live (no process,
resumable); "archived" is left to the application, for its own read-only conversations.

A key may have several conversations (transcripts), each addressable by the `session_id` its
`start` carried. `resume` makes one of them the key's session again; the one it replaces stays
stored, dormant, and can be resumed back. `{"transcript": null}` leaves none current, so the
next message starts a new conversation. A key reaches its own transcripts only.

## HTTP (loopback; `Authorization: Bearer <key>`)

| route | body -> answer |
|---|---|
| `POST /v1/apps/<profile>/sessions/<key>/messages` | `{"text", "context"?, "model"?, "history"?}` -> event stream (`404 unknown_model`, `409 model_mismatch`) |
| `POST /v1/apps/<profile>/sessions/<key>/resume` | `{"transcript": "<id>" \| null, "model"?}` -> `{"session_id", "previous", "model"}` (`404 unknown_transcript` for one the key never had; `model` only with `null`) |
| `GET /v1/apps/<profile>/models` | `{"models": [{id, label, engine, category?, available, reason, context_window}], "default"}` |
| `PUT /v1/apps/<profile>/presence/<key>` | `{"online": true\|false}` -> `{"state"}` |
| `GET /v1/apps/<profile>/sessions` | `{"sessions": [{key, state, last_message_at, last_seen_at, online, reason, model, session_id}]}`; `session_id`: its current conversation, `""` when there is none or it is not known |
| `DELETE /v1/apps/<profile>/sessions/<key>` | delete its conversations -> `{"state": "none", "forgotten", "kept"?}` |

**`history`** is what was said before, as the application keeps it: `[{"role": "user" | "assistant", "content"}]`,
in turn, whole exchanges, the new message apart in `text`. Send it with every message:

- `gateway-chat` remembers nothing, and refuses a conversation that goes on without it;
- `claude` and `codex` remember by themselves, and read it only when they start a session in the middle of a
  conversation, because theirs was lost.

It is passed on and never stored.

Deleting reaches the engine's own copies: Codex's through its `delete` command, Claude's through the
vendor's SDK. `gateway-chat` has none. `kept` lists the conversations whose engine cannot delete them. When one could not be deleted the
answer is `502`, retryable, and nothing is forgotten: without its entry nobody could ask again.

The stream has the model gateway contract's framing (`event: <name>`, one `data:` line of
compact JSON, a blank line; `: ping` comments): `start {session_id, resumed, key, profile}`,
then `status {stage, elapsed_ms, detail}` (contract v1.1: `loading`, `prompt`,
`generating`; a gateway-chat engine relays the gateway's, a Codex or Claude engine says
`prompt` once at the turn's start) / `activity {kind, label, at}` (below) / `json.delta
{partial}` / `text.delta` / `usage` as the engine sends them, then exactly
one of `done {output, text, stop_reason}` - `output` validated against `output_schema` - or
`error {code, message, retryable}` (`schema_mismatch` when it does not validate). A refusal
before the stream is `{"error": {"code", "message", "retryable"}}` with `400
invalid_request`, `401 unauthorized`, `404 unknown_profile` / `unknown_transcript` /
`unknown_model` / `no_turn`, `409 busy` / `model_mismatch`, `429 capacity`, `400 unconfigured` (the
routes file cannot serve it, e.g. an engine with no launch keys) or `500 internal`.
`tests/fixtures/channel-v1/` holds recorded exchanges.

### What a turn is doing

So that a user waiting for a slow answer sees something, and does not send the same message
again:

- **`activity {kind, label, at}`**, `kind` one of `thinking` (sent right after `start`),
  `tool` (a call of one of the model's tools, from an engine that reports them: `claude`;
  `codex` runs without tools, `gateway-chat` says nothing of the model's steps) and `writing`
  (with the first `json.delta`). Two alike in a row are sent once. `label` is the profile's
  `activity_labels` for it, else `Thinking`, `Writing` or `Working`:

  ```toml
  activity_labels = { knowledge_search = "Searching the lessons", book_section_get = "Reading a lesson", thinking = "Pensando", "*" = "Trabajando" }
  ```

  A tool is found by its whole name or the part after its last `__` (`mcp__kb__knowledge_search`);
  `*` is any other tool. Only these words leave the channel: a tool's name never does. One line,
  at most 80 characters each.
- **A busy key's `409`** adds `"turn": {"started_at", "last_activity": {kind, label, at} |
  null}` beside `error`.
- **`GET /v1/apps/<profile>/sessions/<key>/turn`** follows the key's running turn: its
  `start`, last `activity` and last `json.delta` again, then the rest of the stream as it
  happens, up to its `done` or `error`. It can follow as soon as the key is busy, before the
  engine's `start`; a turn given up, or ended without its last event, ends the follower's
  stream with an `error` too. Its `x-turn` is the turn's id, as on the message's own stream.
  `404 no_turn` when none runs. Closing it stops following, never the turn; `DELETE` on the
  same path with `?turn=<x-turn>` gives that turn up, and never the next one.

## Configuration

Option -> environment -> `$XDG_CONFIG_HOME/app-channel/config.toml` (or `APP_CHANNEL_CONFIG`).

| Key | Variable | Default | |
|---|---|---|---|
| `port` | `APP_CHANNEL_PORT` | none: refuses | `--port` |
| `key_env` | `APP_CHANNEL_KEY_ENV` | `APP_CHANNEL_KEY` | the variable holding the bearer key; refuses when unset |
| `host` | `APP_CHANNEL_HOST` | `127.0.0.1` | loopback only: anything else is refused |
| `state_dir` | `APP_CHANNEL_STATE_DIR` | `$XDG_STATE_HOME/app-channel` | `<profile>/sessions.json` |
| `profiles` | `APP_CHANNEL_PROFILES` | every keyed profile | `--profile` |
| `sweep_seconds` | `APP_CHANNEL_SWEEP_SECONDS` | 15 | how often the timers run (and on every request) |
| `ping_seconds` | `APP_CHANNEL_PING_SECONDS` | 10 | silence before a stream says `ping` |
