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
reading operations only: a write is refused and pointed to its command line), `agent` (`agentctl`, every call names its
`root`: a shared server has no directory of its own) and `books` (`bookkit`, read-only, served
only through mounts: below). Each still runs alone with its own
`… mcp` command over stdio.

A server that fails to build is left out and listed with its reason; the others are served.
Each server reads its own configuration from the environment the service starts with, so start
it from where those values are (the unit's `WorkingDirectory` and environment).

## Mounts: one server, several times

A server built from options (a library, an audience) is served once per `[[mounts]]` table of
the config file (`$XDG_CONFIG_HOME/mcp-hub/config.toml`, or `MCP_HUB_CONFIG`). What a mount
points at is this machine's, so it lives there and nowhere in this repository:

```toml
[[mounts]]
name = "kb"                 # served at /kb/mcp
server = "books"            # an installed server's entry point name
options = { library = "~/books", audience = "reader" }
```

A server that a mount names is served only at its mounts, never bare. A mount that is not one
(no name, a name that is not a path, an unknown key, an option that is not a string, number or
boolean) is refused, naming it; a mount of a server that is not installed, and a server whose
builder refuses its options, are listed as left out with the reason. `--only` takes a mount's
name too.

There is no login: every local session reaches every mount. A mount for one audience is that
audience's view of the books, not a lock on the others.

A client adds it as an HTTP server:

```json
{ "mcpServers": { "jiractl": { "type": "http", "url": "http://127.0.0.1:8766/jira/mcp" } } }
```
