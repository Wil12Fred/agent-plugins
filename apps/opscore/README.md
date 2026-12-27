# opscore

What every read-only operations tool in this repository needs, written once.

| Module | |
|---|---|
| `errors` | a small taxonomy where every error carries a `detail` — "klembord is not installed" is half an error; the other half is the command that installs it |
| `output` | one JSON envelope on stdout under `--json`, a readable table otherwise, and a failure path that never emits two envelopes |
| `secrets` | resolve a token from the environment or the OS keyring, and `redact` — the only way one may reach a human |
| `env` | find the project root by walking up for a marker, and export a `.env` without letting it override a real environment variable |
| `rest` | a third party's API as calls described before they are made: injected transport, timeouts, only reads repeated, no redirects, secrets out of errors, no floats |
| `guard` | a confirmation gate that names what a write actually touches, because a wrong-but-scary warning teaches people to skim |
| `agentprofile` | an agent profile written once (`agent.toml` + `prompt.md`) for every engine to translate at launch; a capability the deployment does not map is refused, never started empty |
| `jsonschema` | JSON Schema draft-07 without a dependency: check a schema (what it cannot honour is refused, never ignored), validate an answer, read a partial one as it streams |
| `jsonl` | a JSONL file read from either end, only the lines holding a mark, so a reader stops where it has its answer: a transcript of hundreds of megabytes is read for the few lines a listing wants |
| `sse` | server-sent events: parse a byte stream, write `event:`/`data:` frames, keep a stream alive with `: ping` |

It exists because the alternative was three copies. Extracted from the Slack
bridge, which had already trimmed it down to what a tool that does not own a
database actually needs.
