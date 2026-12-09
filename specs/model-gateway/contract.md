# model-gateway HTTP contract, version 1

Status: **agreed 2026-12-08** - the interface between `model-gateway` and any
application that consumes it (first consumer: a study application's tutor
backend). Both sides build against this file in parallel; a change to it is a
version bump, never an edit in place.

All bodies are JSON (`Content-Type: application/json`). Every request carries
`Authorization: Bearer <gateway key>`. The server listens on loopback only
unless configured otherwise (see README).

## `GET /v1/health`

```json
{"ok": true, "version": "1",
 "profiles": [{"name": "local", "backend": "ollama", "model": "qwen3-coder",
               "structured": true, "streaming": true}]}
```

`structured` says whether the profile's backend can force a JSON Schema
(README, "structured tasks"). Unauthenticated callers get 401 and nothing else.

## `POST /v1/chat` - one conversation turn

```json
{"profile": "local",
 "system": "string",
 "messages": [{"role": "user", "content": "string"},
              {"role": "assistant", "content": "string"}],
 "schema": {"type": "object", "...": "JSON Schema draft-07, optional"},
 "max_tokens": 2048,
 "stream": true,
 "metadata": {"app": "string", "conversation_id": "string"}}
```

- `messages` alternate, start and end with `user`; at most 64; content is text.
- With `schema`, the final answer is an object validated against it (one
  retry with the validation errors; then `schema_mismatch`). A profile with
  `structured: false` refuses a schema with `invalid_request`.
- The gateway keeps **no** conversation state; `metadata` is logged only.

## `POST /v1/tasks` - one structured task

```json
{"profile": "local", "instructions": "string", "input": {} ,
 "schema": {"type": "object"}, "max_retries": 1, "stream": false}
```

`schema` is required; `input` is any JSON value or a string; `max_retries`
0-2 (default 1).

## Responses

`"stream": false` -> `200` with the `done` event's data plus `usage`:

```json
{"id": "gw_01J...", "profile": "local", "model": "qwen3-coder",
 "output": {} , "text": "string", "stop_reason": "end",
 "usage": {"input_tokens": 812, "output_tokens": 240, "cost_estimate": 0.0}}
```

`output` is the validated object when a schema was given, else `null`; `text`
is the raw text (for a schema task, the JSON as text). `stop_reason`:
`end | max_tokens | refusal`.

`"stream": true` -> `200`, `Content-Type: text/event-stream`. Each event is
`event: <name>\ndata: <one-line JSON>\n\n`. Order: `start`, then any number of
`text.delta` / `json.delta`, then `usage`, then exactly one of `done` or
`error`, then the stream closes. Comment lines (`: ping`) may appear at any
time and must be ignored.

| event | data |
|---|---|
| `start` | `{"id", "profile", "model", "version": "1"}` |
| `text.delta` | `{"text"}` - appended to the visible text |
| `json.delta` | `{"partial"}` - the schema object as far as it is known; each one replaces the previous |
| `usage` | `{"input_tokens", "output_tokens", "cost_estimate"}` |
| `done` | `{"output", "text", "stop_reason"}` |
| `error` | `{"code", "message", "retryable"}` |

## Errors

Before a stream starts, errors are HTTP responses with
`{"error": {"code", "message", "retryable"}}`; after it starts, an `error`
event. Codes:

| code | HTTP | retryable | meaning |
|---|---|---|---|
| `unauthorized` | 401 | no | missing or wrong gateway key |
| `invalid_request` | 400 | no | body does not match this contract |
| `unknown_profile` | 404 | no | no such profile; `message` lists the known ones |
| `invalid_schema` | 422 | no | `schema` is not valid draft-07 or uses an unsupported feature |
| `unreachable` | 503 | yes | the profile's backend did not answer |
| `schema_mismatch` | 502 / event | yes | the answer failed the schema after the retries |
| `refusal` | 200 / event | no | the model declined |
| `budget` | 429 | no | the profile's budget is spent |
| `upstream` | 502 / event | depends | the backend failed; `message` carries its reason |

## Conformance fixtures

`apps/model-gateway/tests/fixtures/contract-v1/` holds recorded exchanges
(request, the SSE text, the non-stream body) for: a chat turn, a schema chat
turn, a schema task, `schema_mismatch`, `refusal`, `unreachable`. A consumer
copies them as its fake gateway; the gateway's own tests replay them against
itself.

## v1.1 (additive, 2026-12-08): the `status` event

Owner request: say which stage a slow answer is in. A v1 client ignores an
event it does not know, so this is additive.

```
event: status
data: {"stage": "loading" | "prompt" | "generating", "elapsed_ms": int,
       "detail": {"model": str, "load_estimate_ms": int?, "messages": int?,
                  "prompt_tokens": int?, "tokens": int?, "tokens_per_s": float?,
                  "part": str?}}
```

- `loading`: the backend's model is not resident (Ollama: absent from
  `/api/ps` before the request); repeated about every second with
  `elapsed_ms` until it is resident; `load_estimate_ms` from the last measured
  load of that model, when known.
- `prompt`: resident, no token yet; `messages` and an estimated
  `prompt_tokens`; repeated about every second.
- `generating`: from the first token; about every second with `tokens`,
  `tokens_per_s` and, for a schema answer, `part` = the top-level field being
  written (from the partial object).
- Backends that cannot tell (vendor APIs, codex) emit a single
  `{"stage": "prompt"}` ("thinking") and then their deltas.
- `done` gains `timings`: `{"load_ms", "prompt_ms", "generate_ms"}` when the
  backend reports them (Ollama: load_duration, prompt_eval_duration,
  eval_duration); the usage log records them too.
