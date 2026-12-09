# mcp-hub

One local HTTP service for every installed MCP server. A product offers its server under the
`agent_plugins.mcp` entry point group; the hub serves each at `/<name>/mcp`, and lists them at
`/`. Every session connects to the same process instead of starting its own copy, and all of
them use the code installed in one place.

```bash
mcp-hub list                     # what would be served
mcp-hub serve                    # 127.0.0.1:8766
mcp-hub serve --only jira --port 9000
```

| Key | Variable | Default | |
|---|---|---|---|
| `host` | `MCPHUB_HOST` | `127.0.0.1` | there is no login: keep it on loopback |
| `port` | `MCPHUB_PORT` | `8766` | |
| `only` | `MCPHUB_ONLY` | every installed one | entry point names |

Offered today: `jira` (`jiractl`, read-only: writes stay with its command line), `slack`
(`slack-bridge`, the routes' channels only), `slack-api` (`slackctl`, the Web API's reading
methods only: a write is refused and pointed to `slack`), `gitlab` (`gitlabctl`, the REST API's
reading operations only: a write is refused and pointed to its command line) and `agent` (`agentctl`, every call names its
`root`: a shared server has no directory of its own). Each still runs alone with its own
`… mcp` command over stdio.

A server that fails to build is left out and listed with its reason; the others are served.
Each server reads its own configuration from the environment the service starts with, so start
it from where those values are (the unit's `WorkingDirectory` and environment).

A client adds it as an HTTP server:

```json
{ "mcpServers": { "jiractl": { "type": "http", "url": "http://127.0.0.1:8766/jira/mcp" } } }
```
