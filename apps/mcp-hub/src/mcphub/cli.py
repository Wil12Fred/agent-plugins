"""``mcp-hub``: serve every installed MCP server over one local HTTP port."""

from __future__ import annotations

from typing import Annotated

import typer
from opscore.output import get_output

from mcphub import config, host

app = typer.Typer(
    name="mcp-hub",
    help="Every installed MCP server, over one local HTTP port, each at /<name>/mcp.",
    no_args_is_help=True,
)
Host = Annotated[str | None, typer.Option("--host", help="Address to listen on.")]
Port = Annotated[int | None, typer.Option("--port", help="Port to listen on.")]
Only = Annotated[
    list[str] | None, typer.Option("--only", help="Serve only this server. Repeatable.")
]


def _settings(host_: str | None, port: int | None, only: list[str] | None) -> config.Settings:
    options = {"host": host_, "port": port, "only": only or None}
    found = config.load(options={k: v for k, v in options.items() if v is not None})
    config.use(lambda: found)
    return found


@app.command("list")
def list_(only: Only = None) -> None:
    """The servers that would be served, and any that cannot be."""
    found = _settings(None, None, only)
    get_output().table([s.row() for s in host.build(only=found.only, mounts=found.mounts)])


@app.command()
def serve(host_: Host = None, port: Port = None, only: Only = None) -> None:
    """Serve until stopped. Bind to loopback unless you mean otherwise: there is no login."""
    import uvicorn

    found = _settings(host_, port, only)
    served = host.build(only=found.only, mounts=found.mounts)
    for s in served:
        get_output().warn(f"{s.name}: {s.path} — {s.row()['state']} {s.problem}".rstrip())
    uvicorn.run(
        host.app(served, host=found.host), host=found.host, port=found.port, log_level="warning"
    )


@app.command("config")
def show_config() -> None:
    """Every value in use and where it came from."""
    get_output().table(config.resolve().show())


def main() -> None:
    from opscore.cli import run

    run(app)
