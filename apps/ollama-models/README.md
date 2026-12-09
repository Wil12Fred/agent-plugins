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

**Stages** (contract v1.1, the `status` event): `loading` while the model is absent from
`/api/ps` (measured: Ollama lists a model only once its load has ended, so absence is the
loading signal; `load_estimate_ms` = the last load measured for that model), `prompt` once
it is listed and until the first token (`messages`, `prompt_tokens` estimated at four
characters a token), `generating` from the first token (`tokens`, `tokens_per_s`), each
about once a second. `done` gains `timings` from `load_duration`, `prompt_eval_duration`
and `eval_duration`. The measurement is in the module's docstring.

Tests: `uv run pytest` (against `httpx.MockTransport`, and a fake Ollama over a socket for
the stages). Live, opt-in: `MODEL_GATEWAY_TEST_OLLAMA_URL=<address> uv run pytest -m
integration -s` (`MODEL_GATEWAY_TEST_OLLAMA_MODEL=<model>` too for the schema task; the
stage run takes the first model listed without it, and shows `loading` when the model is
unloaded first).
