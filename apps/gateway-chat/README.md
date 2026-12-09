# gateway-chat

A light engine for **keyed sessions** (`keyed = true` profiles, `specs/app-channel`): no agent
process, the session is a conversation history kept per key, and every turn is one
`POST /v1/chat` to a model gateway that speaks its HTTP contract, version 1
(`specs/model-gateway/contract.md`), with the profile's schema.

Why it exists: measured with a local model, a coding agent's structured output (a synthetic
tool) produced a valid object in 1 of 2 runs, in 44-69 s; the same schema through the gateway's
`/v1/chat`, where the backend constrains decoding, was valid in 5 of 5, in 8-25 s.

It is a worker runtime (entry point `agent_sessions.workers`, key `gateway-chat`) that only
`converse`s: handing it a route's prompt is refused, and there is nothing to start or restart.

## Profile keys

| key | |
|---|---|
| `gateway_url` | the gateway's base address, `http://127.0.0.1:<port>`; required |
| `gateway_key_env` | the variable holding the gateway key; required, read at each turn |
| `gateway_profile` | the gateway profile that answers; required |
| `instructions_file` | absolute path; its text is every turn's `system`; required |
| `max_tokens` | optional; the gateway profile's own limit otherwise |

None has a default: each is refused, naming the key, when missing.

## A turn

- `system` = the instructions, then the running summary once there is one;
- `messages` = the last 40 messages of the history (starting with a user one) and the new
  message, with the application's `context` appended to it as JSON;
- `schema` = the profile's `output_schema`; the gateway validates the answer (one retry);
- events: the gateway's `start` becomes `start {session_id, resumed, model}`; `status`
  (contract v1.1: loading, prompt, generating), `json.delta`, `text.delta`, `usage` are
  relayed unchanged; `done`/`error` are the caller's to send, from the answer this returns.

The history is stored only when the gateway answered (`histories/<conversation_id>.json` in the key's directory,
written whole and moved into place). When it grows past 40 messages, the older ones are folded
into the summary by one `POST /v1/tasks`; if that fails they are kept and the next turn tries
again, and past 80 the oldest are dropped and the summary says how many.

## Several conversations per key

Each conversation is its own file, named by its id (the `session_id` of `start`); the key's
record names the current one. `switch(spec, record, transcript, home)` makes a stored one
current again (the channel's `resume` route) and leaves the previous one stored; a
conversation the key does not have is refused (`None`).

## Models

`models(keys)` asks the gateway (`GET /v1/health`, with the profile's `gateway_url` and
`gateway_key_env`) for its profiles: each is a model, `gateway-chat:<profile>`, available when
its backend can force a schema (`structured`). An unreachable gateway or an unset key is the
reason every model of it is unavailable. `model_key` is `gateway_profile`.

## Tests

`tests/fixtures/contract-v1/` are copies of the gateway's conformance fixtures; the fake
gateway in `tests/conftest.py` replays them over real HTTP.
