# openai-models

The Responses API as a backend of `model-gateway`, with an API key (never a subscription
sign-in), and the translator that lets the coding agent's messages format reach it.

Two entry points, found by the gateway:

| Group | Name | Object |
|---|---|---|
| `model_gateway.backends` | `openai` | `openai_models.backend:KIND` |
| `model_gateway.translators` | `messages-responses` | `openai_models.translator:TRANSLATOR` |

## Configuration

In the gateway's `[profiles.<name>]` table, besides its own keys (`backend = "openai"`, `model`,
`tiers`, `prices`, `budget`, ...):

| Key | | |
|---|---|---|
| `key_env` | required | the variable holding the API key; refused when absent or unset |
| `base_url_env` | optional | a variable holding another base URL; default: the public API host |

Any other key is refused. Nothing has a default that names an account or a model.

Structured output (`/v1/chat` and `/v1/tasks` with a `schema`) uses the Responses API's
`json_schema` text format, `strict` only when the schema allows it (every object
`additionalProperties: false`, every property required); otherwise the gateway's own
validation and retry carry it.

## Known losses through the translator

Listed by `model-gateway doctor` and, per request, in the usage log's `dropped`:

- prompt caching (`cache_control` has no equivalent);
- signed thinking blocks replayed across turns (dropped from history);
- server tools (web search) and their result blocks;
- citations;
- documents other than PDF as files (text and `content` documents are inlined);
- beta header values (each listed as `beta <value>`), and any top-level field the translation
  does not carry (listed as `field <name>`), e.g. `metadata`, `stop_sequences`;
- a user turn left with nothing representable is listed as
  `user turn left empty: unsupported content part: <type>` (the reference refused it with a
  400; the translator port has no way to refuse).

## Provenance

`translator.py` is a port of an MIT-licensed translator; `NOTICE` names it and carries its
licence. 74 of the reference's 101 test functions are carried as fixtures in `tests/fixtures/`
(each case names its source in `go_test`; `(adapted: ...)` says what changed and why). Not
carried, by design: thinking-signature replay (11), mid-conversation tool additions and tool
search (7), server-tool web search (8), one allocation benchmark.

## Tests

```bash
uv run pytest -q                    # fixtures + backend against httpx.MockTransport, no network
OPENAI_API_KEY=... MODEL_GATEWAY_TEST_OPENAI_MODEL=<model> uv run pytest -q -m integration
```
