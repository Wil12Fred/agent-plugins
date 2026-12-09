# ollama-models

The Ollama backend of `model-gateway` (entry point `model_gateway.backends`: `ollama`).

- **Turns** (`/v1/chat`, `/v1/tasks`) go to Ollama's native `/api/chat`; a JSON Schema is
  forced with its `format` field (structured output), so profiles report `structured: true`.
- **The coding agent's format** goes to Ollama's own `/v1/messages` unchanged: no translator.
  `count_tokens` is forwarded; whatever Ollama answers (404 included) reaches the client.

| Profile key | | |
|---|---|---|
| `base_url_env` | required | the variable holding Ollama's address; there is no default |
| `keep_alive` | optional | passed to `/api/chat` |

Known losses: a refusal is plain text (no refusal stop reason); betas, prompt caching and
signed thinking depend on the server.

Tests: `uv run pytest` (10, against `httpx.MockTransport`). Live, opt-in:
`MODEL_GATEWAY_TEST_OLLAMA_URL=<address> MODEL_GATEWAY_TEST_OLLAMA_MODEL=<model> uv run pytest -m integration`.
