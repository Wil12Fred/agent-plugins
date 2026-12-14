# model-gateway

A local model gateway: one HTTP surface on loopback, several model backends behind it. It
serves two kinds of caller:

- **applications**, through contract version 1 (`specs/model-gateway/contract.md`):
  `GET /v1/health`, `POST /v1/chat`, `POST /v1/tasks`, one event stream whatever the backend,
  answers validated against a JSON Schema (draft-07) with retries;
- **the coding agent**, through its own wire format (the "messages" format):
  `POST /v1/messages`, `POST /v1/messages/count_tokens`, `GET /v1/models` - passed through to a
  backend that speaks it, translated for one that does not.

The core names no provider. Backends and translators are other packages, found by the entry
points `model_gateway.backends` and `model_gateway.translators` (ports in
`model_gateway.ports`; `model_gateway.upstream` holds the HTTP plumbing a backend may share).
In this repository: `anthropic-models`, `ollama-models`, `openai-models`.

```bash
model-gateway serve [--profile P] [--port N]  # refuses without a port, a key, or off loopback
model-gateway profiles                        # profiles; /v1/messages direct or translated
model-gateway doctor                          # requirements, reachability, known losses
model-gateway try P "prompt"                  # one round trip in process
model-gateway task --profile P --schema F [--input F|-]   # validated JSON; exit 3 on mismatch
model-gateway config show | example
```

## Configuration

Option -> environment -> `$XDG_CONFIG_HOME/model-gateway/config.toml` (or
`MODEL_GATEWAY_CONFIG`). Server keys at the top level or under `[server]`.

| Key | Variable | Default | |
|---|---|---|---|
| `port` | `MODEL_GATEWAY_PORT` | none: refuses | `--port` |
| `key_env` | `MODEL_GATEWAY_KEY_ENV` | `MODEL_GATEWAY_KEY` | the variable holding the gateway key; refuses when unset |
| `host` | `MODEL_GATEWAY_HOST` | `127.0.0.1` | another address needs `allow_remote` |
| `allow_remote` | `MODEL_GATEWAY_ALLOW_REMOTE` | false | `--allow-remote` |
| `profile` | `MODEL_GATEWAY_PROFILE` | none | the profile plain `/v1/messages` serves |
| `ping_seconds` | `MODEL_GATEWAY_PING_SECONDS` | 10 | silence before a stream says `ping` |

```toml
[profiles.local]
backend = "ollama"                  # an installed backend's key
model = "<model>"
tiers = { large = "<model>", medium = "<model>", small = "<model>" }
prices = { input = 0, output = 0 }  # per million tokens, for `cost_estimate`
base_url_env = "OLLAMA_URL"         # backend keys: see each backend's README
```

## Routes beyond contract v1

- `/profiles/<name>/v1/messages`, `.../v1/messages/count_tokens`, `.../v1/models` - the
  frontend for one profile, so one gateway serves several (the client's base URL is
  `http://127.0.0.1:<port>/profiles/<name>`);
- `GET /profiles/<name>` - model, tiers, `translated`, `full_fidelity`: what `claude-sessions`
  reads to configure a `gateway:<profile>` child.

Every route needs the key (`Authorization: Bearer` or `x-api-key`), compared in constant time.

## Decisions

- **No new dependency.** The server is the standard library's `ThreadingHTTPServer` (HTTP/1.1,
  chunked streams); upstream calls use `httpx`, already in the workspace through `opscore`;
  the JSON Schema validator is written here (`schema.py`: draft-07 minus remote `$ref`;
  `format` is an annotation). A keyword it does not implement is refused as
  `invalid_schema`, never ignored, and the root must be `"type": "object"`.
- **It writes nothing to disk** and keeps no account of its requests. What each took goes to whoever asked,
  in `usage`. It had a log, a command to read it and a daily limit worked out from it; a profile that still
  sets `budget` is refused, so that nobody counts on a limit that is not there.
- **An unknown model on `/v1/messages`** goes to the profile's `model`, and the answer's `model` says which; a tier name (`large`, `medium`, `small`) maps to its model.
- **Refusal without streaming** is a 200 with `stop_reason: "refusal"` and `output: null`;
  while streaming it is the `error` event with code `refusal`.
- A backend that cannot be configured (missing variable) answers `upstream` with
  `unconfigured: <reason>`: contract v1 has no `unconfigured` code.
- **Stages (contract v1.1).** A backend reports which stage a slow answer is in (`Status`
  in the ports: `loading`, `prompt`, `generating`) and where the time went (`Timings`); the
  gateway relays it as the `status` event on `/v1/chat` and `/v1/tasks` streams, adds
  `model`, `elapsed_ms` (since the request arrived) and, for a schema answer, `part` (the
  top-level field being written), and passes at most one per stage about every second
  (`STATUS_GAP`) - a new stage goes at once, and a schema retry says `prompt` again. `done`
  carries the summed `timings` when the backend reported them.
  A backend that cannot tell the stages (a vendor API) says `prompt` once it is answering.

## Tests

`uv run pytest` (96 tests): config refusals, the schema subset, contract v1 in process, the
HTTP surface over a real socket, and the six conformance fixtures under
`tests/fixtures/contract-v1/` replayed against a running server. Re-record them only on a
contract change: `MODEL_GATEWAY_RECORD=1 uv run pytest tests/test_contract_fixtures.py`.
