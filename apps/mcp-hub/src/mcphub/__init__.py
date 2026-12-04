"""One local HTTP service for every installed MCP server.

A product offers its server under the ``agent_plugins.mcp`` entry point group, as a function
that builds it; the hub serves each at ``/<name>/mcp``. It imports none of them by name.
"""
