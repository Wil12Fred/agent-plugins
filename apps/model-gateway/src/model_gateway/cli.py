"""``model-gateway``: serve, inspect and try the configured profiles."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import ConfigError, ValidationError
from opscore.output import Output, get_output, set_output

from model_gateway import config, discovery, service
from model_gateway.errors import GatewayError, SchemaMismatch
from model_gateway.gateway import Gateway

app = typer.Typer(
    name="model-gateway",
    help="A local model gateway: one HTTP surface, several model backends.",
    no_args_is_help=True,
)
config_app = typer.Typer(help="What is configured, and from where.", no_args_is_help=True)
app.add_typer(config_app, name="config")

ProfileOpt = Annotated[str | None, typer.Option("--profile", help="A configured profile.")]


@app.callback()
def _root(
    ctx: typer.Context,
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))


def _settings(**options: Any) -> config.Settings:
    found = config.load(options={k: v for k, v in options.items() if v is not None})
    for warning in found.warnings:
        get_output().warn(warning)
    return found


def _gateway(found: config.Settings, *, key: str = "") -> Gateway:
    return Gateway(
        profiles=found.profiles,
        kinds=discovery.backends(),
        translators=discovery.translators(),
        key=key,
        active=found["profile"],
        ping_seconds=found["ping_seconds"],
    )


@app.command()
def serve(
    profile: ProfileOpt = None,
    port: Annotated[int | None, typer.Option("--port", help="Port; required.")] = None,
    host: Annotated[str | None, typer.Option("--host", help="Address to bind.")] = None,
    allow_remote: Annotated[
        bool, typer.Option("--allow-remote", help="Allow a non-loopback address.")
    ] = False,
) -> None:
    """Serve until stopped. Refuses without a port, without a key, and off loopback."""
    from model_gateway.server import GatewayServer

    found = _settings(
        port=port,
        host=host,
        allow_remote=allow_remote or None,
        profile=profile,
    )
    bound = config.require_port(found)
    key = config.require_key(found)
    address = config.require_bind(found)
    gateway = _gateway(found, key=key)
    if gateway.active:
        gateway.profile_for_messages("")
    out = get_output()
    if ":" in address:
        GatewayServer.address_family = socket.AF_INET6
    server = GatewayServer((address, bound), gateway)
    out.info(f"model-gateway on http://{address}:{bound} — profiles: {', '.join(found.profiles)}")
    try:
        server.serve_forever()
    finally:
        server.server_close()


def _profile_rows(gateway: Gateway, check: bool) -> list[dict[str, Any]]:
    rows = []
    for name, profile in sorted(gateway.profiles.items()):
        row: dict[str, Any] = {"profile": name, "backend": profile.backend, "model": profile.model}
        try:
            opened = gateway.backend(profile)
            translator = gateway.translator(opened)
            row["messages"] = "translated" if translator else "direct"
            row["structured"] = opened.structured
            if check:
                row["healthy"] = opened.healthy()
                row["requirements"] = [
                    {"name": r.name, "satisfied": r.satisfied, "purpose": r.purpose, "fix": r.fix}
                    for r in opened.requirements()
                ]
                row["losses"] = list(opened.losses)
        except ConfigError as exc:
            row["problem"] = exc.message
        rows.append(row)
    return rows


@app.command()
def profiles() -> None:
    """The configured profiles and their backend status."""
    gateway = _gateway(_settings())
    get_output().table(_profile_rows(gateway, check=False))


@app.command()
def doctor() -> None:
    """Requirements, reachability and known losses, per profile."""
    found = _settings()
    gateway = _gateway(found)
    rows = _profile_rows(gateway, check=True)
    report = {
        "port": found["port"],
        "key_env": found["key_env"],
        "key_set": bool(_quiet_key(found)),
        "backends_installed": sorted(gateway.kinds),
        "translators_installed": [f"{t.source}->{t.target}" for t in gateway.translators],
        "profiles": rows,
    }
    get_output().result(report)


def _quiet_key(found: config.Settings) -> str:
    try:
        return config.require_key(found)
    except ConfigError:
        return ""


def _run(gateway: Gateway, request: service.Request) -> tuple[int, dict[str, Any]]:
    try:
        return service.collect(service.run(gateway, request))
    except GatewayError as exc:
        return exc.status, exc.body()


@app.command("try")
def try_(
    profile: Annotated[str, typer.Argument(help="A configured profile.")],
    prompt: Annotated[str, typer.Argument(help="One user message.")],
) -> None:
    """One non-interactive round trip, in process; prints the exchange."""
    gateway = _gateway(_settings())
    request = service.parse_chat(
        {"profile": profile, "messages": [{"role": "user", "content": prompt}]}
    )
    status, body = _run(gateway, request)
    _answer(status, body)
    if status != 200:
        raise SystemExit(1)


@app.command()
def task(
    profile: Annotated[str, typer.Option("--profile", help="A configured profile.")],
    schema: Annotated[Path, typer.Option("--schema", help="A JSON Schema file (draft-07).")],
    instructions: Annotated[
        str, typer.Option("--instructions", help="What to do with the input.")
    ] = "Do what the input asks.",
    input_: Annotated[
        str | None, typer.Option("--input", help="A file, or - for stdin. JSON or text.")
    ] = None,
    retries: Annotated[int, typer.Option("--max-retries", min=0, max=2)] = 1,
) -> None:
    """Prints the validated JSON on stdout; exit 3 on a schema mismatch."""
    gateway = _gateway(_settings())
    try:
        loaded = json.loads(schema.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"--schema {schema}: {exc}") from None
    given: Any = None
    if input_ is not None:
        text = sys.stdin.read() if input_ == "-" else Path(input_).read_text(encoding="utf-8")
        try:
            given = json.loads(text)
        except json.JSONDecodeError:
            given = text
    try:
        request = service.parse_task(
            {
                "profile": profile,
                "instructions": instructions,
                "input": given,
                "schema": loaded,
                "max_retries": retries,
            }
        )
    except GatewayError as exc:
        raise ValidationError(f"{exc.code}: {exc.message}") from None
    status, body = _run(gateway, request)
    if status == 200 and body.get("output") is not None:
        typer.echo(json.dumps(body["output"], ensure_ascii=False, indent=2))
        return
    error = body.get("error", {})
    if error.get("code") == "schema_mismatch":
        raise SchemaMismatch(error["message"])
    _answer(status, body)
    raise SystemExit(1)


def _answer(status: int, body: dict[str, Any]) -> None:
    out = get_output()
    if out.json_mode:
        out.result({"status": status, **body})
    else:
        typer.echo(json.dumps({"status": status, **body}, ensure_ascii=False, indent=2))


@config_app.command("show")
def config_show() -> None:
    """Every value in use and where it came from, secrets redacted."""
    found = _settings()
    rows = found.config.show()
    rows += [
        {"key": f"profiles.{p.name}", "value": f"{p.backend} {p.model}", "source": "file"}
        for p in found.profiles.values()
    ]
    get_output().table(rows)


@config_app.command("example")
def config_example() -> None:
    """A commented template."""
    typer.echo(config.example())


def main() -> None:
    from opscore.cli import run

    run(app)
