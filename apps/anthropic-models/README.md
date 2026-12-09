# anthropic-models

The Anthropic API (Messages) backend of `model-gateway` (entry point
`model_gateway.backends`: `anthropic`). Public behaviour only: the API's published docs.

- **The coding agent's format** is passed through as bytes: `anthropic-version`,
  `anthropic-beta` and every other header go unchanged; only the credential is replaced by the
  profile's API key. `count_tokens` is forwarded to the API's own endpoint. Errors come back
  unchanged. `full_fidelity: true`, so `claude-sessions` leaves the client's features on.
- **Turns** stream from `/v1/messages`; a JSON Schema is forced with `output_config.format`.
  The compiler refuses some constraints (bounds, `oneOf`, `not`, ...), so the schema sent is a
  looser, compilable copy; the gateway validates the answer against the caller's full schema.
  The API wants every object closed (`additionalProperties: false`), so a schema holding a map
  is not forced: it goes in the system prompt and the gateway's validation with retry holds it.

| Profile key | | |
|---|---|---|
| `key_env` | required | the variable holding the API key |
| `base_url_env` | optional | a variable holding another address; else the public API host |
| `api_version` | optional | the version header of the gateway's own turns |

Tests: `uv run pytest` (10, against `httpx.MockTransport`, including the byte-identical
pass-through through a running gateway). Live, opt-in:
`ANTHROPIC_API_KEY=... MODEL_GATEWAY_TEST_MESSAGES_MODEL=<model> uv run pytest -m integration`.
