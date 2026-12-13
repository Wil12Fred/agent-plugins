# A local model gateway: one coding agent, several model backends

Status: **implemented** (2026-12-08); its live acceptance is still to be run. `apps/model-gateway` (core, contract v1,
frontend), `apps/anthropic-models`, `apps/ollama-models`, `apps/openai-models` (backend and
the messages <-> responses translator), and `gateway:<profile>` in `claude-sessions`. Offline
suites green; the live legs (acceptance 4, 8 against real backends) are opt-in tests that skip
without keys / a running Ollama and **have not been run**. Decisions taken while building are
recorded at the end ("Decisions taken").

```yaml
verified_at: 2026-12-08
evidence: >-
  vendor documentation read on that date (links under "Sources"), and two
  third-party gateways read at source level (not run): one written in Go
  (~450k lines), one in TypeScript (~240k lines, its protocol translator in an
  external package carried with ~1.9k lines of local patches).
```

Re-check every row marked *(docs)* before relying on it: the client and the
providers move weekly.

## Why

The coding agent (Claude Code) talks to exactly one wire format: the Messages
API at `ANTHROPIC_BASE_URL`. `claude-sessions` already chooses between two
backends for a session - the vendor's own (`claude-code`) and a local Ollama
(`ollama`), which has served `/v1/messages` natively since v0.14 *(docs)*.
What is missing is a third choice: **a model behind a different wire format**
(the Responses / Chat Completions format), and a single place to hold keys,
budgets, routing and usage logs for all of them.

## What this is not

- **Not a way to spend a consumer chat subscription from another client.** A
  subscription's sign-in belongs to the vendor's own clients and to apps
  registered for it. The third-party gateways that do this present the
  official client's id, originator and a pinned user agent - impersonation,
  which the vendor's terms name - and their maintenance is a weekly chase of
  that client's releases. Out of scope, permanently. A subscription is used
  through its own client, which `codex-sessions` already drives as a
  first-class engine next to `claude-sessions`.
- **Not supported by the coding agent's vendor for non-vendor models.** Its
  gateway documentation says routing to other models through any gateway is
  unsupported *(docs)*. Expect degraded features (below) and breakage when the
  client adds a feature; the gateway's job is to fail loudly, not to hide it.
- **Not a replacement for Ollama's own endpoint.** Ollama needs no
  translation; the `ollama` backend of `claude-sessions` stays as it is.

## Shape

```
 claude-sessions  backend = claude-code | ollama | gateway:<profile>
        │ ANTHROPIC_BASE_URL=http://127.0.0.1:<port>  ANTHROPIC_AUTH_TOKEN=<gateway key>
        ▼
 model-gateway   (neutral core: names no provider)
   frontends ── messages wire format (inbound, streaming, count_tokens)
   router    ── profile -> backend + model, aliases for the client's tiers
   backends  ── found by entry point `model_gateway.backends`
   translators ─ found by entry point `model_gateway.translators` (format pairs)
   usage log, budgets, key check, bind guard
        │
        ├── anthropic-models  backend: passthrough to the vendor API (API key)
        ├── ollama-models     backend: passthrough to a local Ollama (no translation)
        └── openai-models     backend: Responses API (API key)
                              + translator messages <-> responses
```

Follows `apps/ARCHITECTURE.md`: every package is a product on its own, joined
by entry points; the core names no provider (provider packages may, under the
*Integrations: public behaviour only* exception of `CONTRIBUTING.md`).

### Packages

| Package | Is | May import | Must never name |
|---|---|---|---|
| `model-gateway` | server, router, ports, CLI `model-gateway` | `opscore` | a provider, an agent, a session manager |
| `anthropic-models` | backend + the messages frontend (the format is theirs) | `opscore`, `model-gateway` ports | another provider |
| `ollama-models` | backend | same | another provider |
| `openai-models` | backend + translator messages <-> responses | same | another provider |
| `claude-sessions` | gains backend `gateway:<profile>` | as now | a provider other than its own client |

### Ports (`model_gateway.ports`, `typing.Protocol` + frozen dataclasses)

- **Backend**: `key`, `formats` (wire formats it accepts), `models()` (list,
  for `/v1/models` discovery), `send(request, *, stream) -> response | stream`,
  `count_tokens(request) -> int | None`, `requirements()` (the variables it
  needs, `healthy()`), `texts`.
- **Translator**: `source`, `target` (format names), `request(body) -> body`,
  `stream(events) -> events`, `response(body) -> body`, `error(body) -> body`.
  A pair is registered once; the router picks backend + translator, and
  refuses a profile whose backend has no path from the frontend format.

### Configuration

Option -> environment -> `$XDG_CONFIG_HOME/model-gateway/config.toml`, as the
other apps. No defaults that name anything (*Refuse rather than guess*):

```toml
[server]
port = 4140            # required; there is no default port
key_env = "MODEL_GATEWAY_KEY"    # required; the server refuses to start without it

[profiles.local]
backend = "ollama"
base_url_env = "OLLAMA_URL"
model = "<a tool-capable model>"
tiers = { large = "<model>", medium = "<model>", small = "<model>" }

[profiles.responses]
backend = "openai"
key_env = "<variable holding the API key>"
model = "<model>"
tiers = { large = "<model>", medium = "<model>", small = "<model>" }
budget = { daily_usd = 5 }
```

`tiers` maps the client's three aliases (its default large / medium / small
model variables) so its background and sub-agent calls land on a real model -
the failure measured in the Go gateway, which needs every auxiliary model name
aliased by hand.

## Contract with the client *(docs: the vendor's gateway protocol page)*

The frontend must:

1. Serve `POST /v1/messages` (streaming `text/event-stream`) and, when the
   backend can count, `POST /v1/messages/count_tokens`; otherwise answer 404
   so the client falls back to estimates.
2. Forward `anthropic-version` and `anthropic-beta` unchanged to a passthrough
   backend; a translating backend drops betas it cannot honour **and says so
   in the usage log**.
3. Pass SSE `ping` events through (the client's idle timeout counts on them).
4. Return upstream error bodies unchanged in the client's error shape - the
   client's retry logic matches their wording.
5. Treat header and body field lists as open: unknown fields pass through to a
   passthrough backend and are listed, not silently dropped, by a translator.
6. Serve `GET /v1/models` from the active profile, for the client's model
   discovery switch.

On the client side, `claude-sessions` sets, for a `gateway:<profile>` session
only (never the caller's own environment - the rule `backend.py` already
keeps): the base URL, the gateway key as bearer token, an empty API key, the
three tier variables, and for non-vendor models the switches that stop the
client sending what they reject (adaptive thinking, experimental betas) or a
`modelOverrides` entry *(docs)*.

## The translator (messages <-> responses)

Written in Python here. The Go gateway's translator (MIT) is the reference: its
mapping table and its 128 test cases are ported as fixtures, with attribution
in the package's `NOTICE`. Mapping:

| Messages | Responses |
|---|---|
| `system` blocks | a `developer` message |
| `tool_use` / `tool_result` | `function_call` / `function_call_output`; images inside results kept |
| tool names longer than the target's limit | shortened with a reversible map |
| `thinking` budget / effort | `reasoning.effort`; returned reasoning summaries become `thinking` deltas |
| `image` (base64), `document` | `input_image`, `input_file` |
| stream events | `message_start` / `content_block_*` / `message_delta` / `message_stop` from `response.*` events; stop reasons mapped |
| `cache_control` | dropped, logged (no equivalent) |

Known losses, documented in the package and in `model-gateway doctor`: prompt
caching, signed thinking blocks across turns, server tools (web search),
citations, PDFs where unsupported.

## Security

- Binds `127.0.0.1` only. Another address needs `--allow-remote` **and** a key;
  the Go gateway reviewed binds every interface by default and, with no keys
  configured, lets every request through - the failure this rule exists for.
- The gateway key is required, always; compared in constant time.
- Provider keys are read from the environment through `opscore.secrets`, never
  written to the config file or the log.
- Request and response **bodies are not logged** by default; the usage log
  holds time, profile, model, token counts, cost estimate, latency, status.
  `--log-bodies` writes them to a 0600 file and says so on start.
- No remote call except the configured backends: no model catalogue fetched
  from a third party, no self-update, no telemetry.

## Commands

```bash
model-gateway serve [--profile P]          # refuses without port and key
model-gateway profiles                     # configured profiles and their backend status
model-gateway doctor                       # requirements, reachability, known losses per profile
model-gateway usage [--since 1d] [--json]  # from the usage log
model-gateway try P "prompt"               # one non-interactive round trip, prints the translated exchange
claude-sessions new "prompt" --backend gateway:responses --cwd DIR
```

## Acceptance criteria

Evidence is a side effect (a log line, a file, a response body), never the
model's own claim - as in `specs/claude-codex-plugin-support`.

1. `model-gateway serve` refuses without a port, without a key, and on a
   non-loopback address without `--allow-remote`; each error names the
   variable or flag that fixes it.
2. Through the `anthropic-models` backend, a recorded client session
   (streaming, tools, thinking, count_tokens, an error) is byte-identical to the
   upstream exchange apart from the auth header.
3. Through `ollama-models`, the same session works with no translator loaded.
4. Through `openai-models`, the ported translator fixtures pass, and a live
   session (with a key, opt-in test) completes a task that reads a file, runs
   a tool and edits a file; dropped features appear in the usage log.
5. The client's background and sub-agent calls land on the profile's tier
   models (usage log shows the three).
6. `claude-sessions` sets the gateway variables for a `gateway:<profile>` child
   only; a plain session started afterwards has none of them.
7. `make check` and `make namegate` green; `apps/tests/test_layers.py` holds
   the new packages to the import table above.

## Open decisions for the owner

1. **Translator: own port (proposed) or a library dependency** (LiteLLM's
   proxy speaks `/v1/messages` and translates to many providers). The port is
   ~3k lines with a known mapping and no new dependency tree; the library is
   less code here but a large dependency to vet (`vetting-third-party-tooling`)
   and its own compatibility matrix marks the Responses provider untested with
   this client *(docs)*.
2. Whether budgets stop requests (hard) or only warn (soft) when exceeded.
3. Whether `mcp-hub` should expose `model-gateway usage` as a tool.

## Sources (read 2026-12-08)

- Client gateway docs: `code.claude.com/docs/en/llm-gateway`,
  `.../llm-gateway-protocol`, `.../env-vars`, `.../model-config`.
- Ollama: `docs.ollama.com/integrations/claude-code`,
  `docs.ollama.com/api/anthropic-compatibility`.
- Responses API and sign-in terms: `platform.openai.com/docs/api-reference/responses`,
  `openai.com/policies/sign-in-with-chatgpt-terms/`, `learn.chatgpt.com/docs/auth`.
- Reference implementations read at source level (MIT):
  `github.com/router-for-me/CLIProxyAPI` (`internal/translator/codex/claude`),
  `github.com/musistudio/claude-code-router`.

## Addendum (2026-12-08): structured tasks and one event stream

An application (a tutor, an authoring tool) needs two things the coding agent
does not: an answer that **matches a JSON Schema** whatever the backend, and a
**stream it can render without knowing the backend**. Measured on the vendor
docs the same day: the coding agent's CLI forces a schema only for its own
models (`claude -p --output-format json --json-schema`, answer in
`structured_output`, absent on refusal); its docs tell gateways to turn
structured outputs off for other models (`CLAUDE_CODE_DISABLE_STRUCTURED_OUTPUTS=1`).
Each backend forces a schema differently - the Messages API with
`output_config.format` (GA), Ollama's native `/api/chat` with `format: <schema>`,
the Responses API with a strict `json_schema` text format. So the gateway owns
it, not the CLI.

### `POST /v1/tasks`

```json
{"profile": "local", "instructions": "...", "input": {...} | "text",
 "schema": {JSON Schema draft-07}, "stream": true, "max_retries": 1}
```

The backend package maps `schema` to its native mechanism (above); the core
then **validates** the result against the schema, retries once with the
validation errors appended, and fails with `schema_mismatch` after that. A
backend with no native mechanism is refused for schema tasks rather than
prompted and hoped for. CLI: `model-gateway task --profile P --schema F
[--input F|-]` prints the validated JSON on stdout; exit 3 on mismatch.

### `POST /v1/chat`

A conversation turn for an application (not the coding agent): `{profile,
system, messages, tools?, schema?}`. The gateway holds no conversation state;
the application stores its own history (it is the application's private data).

### The event stream (both endpoints, `text/event-stream`, `version: 1`)

| event | data |
|---|---|
| `start` | `{id, profile, model, version}` |
| `text.delta` | `{text}` |
| `json.delta` | `{partial}` - best-effort partial object while a schema task streams |
| `tool.call` | `{id, name, input}` |
| `usage` | `{input_tokens, output_tokens, cost_estimate}` |
| `done` | `{output}` - the full text, or the **validated** object for a schema task |
| `error` | `{code, message, retryable}` - codes: `unconfigured`, `unreachable`, `schema_mismatch`, `refusal`, `budget`, `upstream` |

Every backend package translates its own stream into these events; an
application never sees a vendor event. Acceptance additions:

8. The same schema task against three profiles (vendor, Ollama, Responses)
   returns objects that validate; a deliberately impossible schema yields
   `schema_mismatch` after one retry.
9. A recorded stream from each backend maps to the table above with nothing
   vendor-specific left (fixture tests).

## Decisions taken (2026-12-08, while building)

- **Open decision 1 - translator:** own port (Python, `openai-models`), as proposed; no
  library dependency. Attribution in `apps/openai-models/NOTICE`.
- **Open decision 2 - budgets: soft by default.** Exceeding `daily_usd` warns on stderr and
  marks the usage-log line `over_budget`; `budget.mode = "hard"` refuses with `budget` (429).
  Soft because the cost is an estimate from prices the operator configures (`prices` per
  million tokens; a budget without prices is refused at load).
- **Open decision 3 (`mcp-hub` tool):** not done.
- **Dependencies: none new.** The HTTP server is the standard library's threading server;
  upstream calls use `httpx` (already a workspace dependency via `opscore`); the draft-07
  validator is written in `model_gateway/schema.py` (no remote `$ref`, `format` not
  asserted; anything else unimplemented is refused as `invalid_schema`). So the
  `vetting-third-party-tooling` procedure had nothing to vet.
- **Routing for the coding agent:** `/profiles/<name>/v1/...` serves any profile (the client's
  base URL carries the profile), plain `/v1/...` the `--profile` one. A model the profile does
  not know goes to the profile's `model` (logged as `model_asked`); a tier name maps to its model.
- **`GET /profiles/<name>`** (outside contract v1) gives a launcher the model, tiers and
  `full_fidelity`; `claude-sessions` reads it and sets, for the child only:
  `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_API_KEY=""`, `ANTHROPIC_MODEL`,
  `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL` (large, medium, small) and, unless
  `full_fidelity`, `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS`, `..._ADAPTIVE_THINKING`,
  `..._STRUCTURED_OUTPUTS` (docs: code.claude.com env-vars, read 2026-12-08).
- **Contract readings** (the contract is unchanged): a non-streaming refusal is a 200 body with
  `stop_reason: "refusal"`, `output: null`; streaming, it is the `error` event `refusal`. The
  addendum's `unconfigured` code is not in contract v1, so a backend missing its settings
  answers `upstream` with `unconfigured: <reason>`. A schema turn streams `json.delta` only (no
  `text.delta`); on a retry the next `json.delta` replaces the previous one. `/v1/chat` and
  `/v1/tasks` refuse unknown body fields (`invalid_request`); the README's `tools?` is not in
  the contract and is not accepted.
