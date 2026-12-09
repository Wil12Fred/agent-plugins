"""``slackctl`` — any Slack Web API method, by its own name.

slackctl conversations.history --channel C123 --limit 50 --paginate
slackctl chat.update --channel C123 --ts 1712.0001 --text "fixed" --confirm-prod-write
slackctl chat-post-message --channel C123 -F 'blocks=@blocks.json' --confirm-prod-write
slackctl api describe chat.postMessage
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore import apigateway as gw
from opscore.errors import ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import get_output

from slackctl import client, config, methods

app = typer.Typer(
    name="slackctl",
    help="The whole Slack Web API: `slackctl <method> --arg value`; `api list` lists them.",
    no_args_is_help=True,
)
api = typer.Typer(help="Slack's methods: list, describe, call.", no_args_is_help=True)
app.add_typer(api, name="api")

_PASS = {"ignore_unknown_options": True, "allow_extra_args": True}
_AS = Annotated[str, typer.Option("--as", help="user (default, SLACK_TOKEN) or bot.")]


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    from opscore.output import Output, set_output

    set_output(Output(json_mode=json_mode, quiet=quiet))


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).expanduser().read_text(encoding="utf-8")


def arguments(args: gw.Arguments) -> dict[str, Any]:
    """Slack has one bag of arguments: the flags, plus ``-f``/``-F`` fields or ``--input``."""
    bag: dict[str, Any] = {}
    for name, values in args.params.items():
        bag[name] = values[0] if len(values) == 1 else ",".join(values)
    extra = gw.body(args, read=_read)
    if extra is not None:
        if not isinstance(extra, dict):
            raise ValidationError("--input must hold a JSON object of arguments")
        bag.update(extra)
    return bag


def run(name: str, tokens: list[str]) -> None:
    out = get_output()
    args = gw.parse(tokens)
    identity = args.params.pop("as", ["user"])[-1]
    method = methods.table().get(name)
    if not method.known:
        hint = f" (did you mean {', '.join(method.closest)}?)" if method.closest else ""
        out.warn(f"{method.name} is not in Slack's published description; sent as is{hint}")
    bag = arguments(args)
    expected = {a.name for a in method.args}
    if method.known and (unknown := sorted(set(bag) - expected - {"cursor", "limit", "page"})):
        out.warn(f"{method.name} does not describe {', '.join(unknown)}; Slack decides")
    if missing := [a.name for a in method.args if a.required and a.name not in bag]:
        out.warn(f"{method.name} usually needs {', '.join(missing)}")
    if args.flags.get("paginate") == "true" and not method.reads:
        raise ValidationError(
            f"--paginate is for reads; {method.name} writes",
            detail="paging repeats a call, and a write must be sent once",
        )
    if args.flags.get("dry-run") == "true":
        out.result({"dry_run": True, "method": method.name, "as": identity, "args": bag})
        return
    if not method.reads:
        check_write(
            WriteIntent(f"call {method.name}", f"Slack as {identity}", Consequence.EXTERNAL),
            dry_run=False,
            confirmed=args.flags.get("confirm-prod-write") == "true",
        )
    slack = client.Slack(config.token(identity))
    if args.flags.get("paginate") == "true":
        out.result(client.every_page(slack, method.name, bag))
    else:
        out.result(slack.call(method.name, bag, reads=method.reads))


@api.command("list")
def api_list(
    text: Annotated[str, typer.Argument(help="Words to look for.")] = "",
    writes: Annotated[bool, typer.Option("--writes", help="Only methods that write.")] = False,
) -> None:
    """Slack's methods, filtered by words."""
    found = [m for m in methods.table().search(text) if not writes or not m.reads]
    get_output().result(
        {
            "count": len(found),
            "methods": [
                {"name": m.name, "reads": m.reads, "summary": m.summary[:100]} for m in found
            ],
        }
    )


@api.command("describe")
def api_describe(name: Annotated[str, typer.Argument(help="chat.postMessage")]) -> None:
    """A method's arguments, which are required, and its documentation page."""
    get_output().result(methods.table().get(name).view())


@api.command("call", context_settings=_PASS)
def api_call(
    ctx: typer.Context, name: Annotated[str, typer.Argument(help="chat.postMessage")]
) -> None:
    """Call a method: `--arg value`, `-F key=<typed or @file>`, or `--input args.json`.

    Same as `slackctl <method> …`. Reserved: --as, --dry-run, --paginate,
    --confirm-prod-write (every write needs it).
    """
    run(name, list(ctx.args))


@api.command("spec")
def api_spec(
    refresh: Annotated[bool, typer.Option("--refresh", help="Download it again now.")] = False,
) -> None:
    """Where the published description is cached, and how many methods it has."""
    found = methods.table(refresh=refresh)
    get_output().result(
        {
            "methods": len(found.by_name),
            "url": methods.SOURCE.url,
            "cache": str(methods.cache_dir() / f"{methods.SOURCE.key}.json"),
            "note": "Slack stopped updating it; a method it lacks still works by name",
        }
    )


@app.command("upload")
def upload(
    path: Annotated[Path, typer.Argument(help="The file.", exists=True, dir_okay=False)],
    channel: Annotated[
        str | None, typer.Option("--channel", help="Share it there; omit to only upload.")
    ] = None,
    thread_ts: Annotated[str | None, typer.Option("--thread-ts", help="In this thread.")] = None,
    title: Annotated[str | None, typer.Option("--title")] = None,
    comment: Annotated[str | None, typer.Option("--comment", help="The message with it.")] = None,
    identity: _AS = "user",
    confirm: Annotated[bool, typer.Option("--confirm-prod-write")] = False,
) -> None:
    """Upload a file (Slack's three-call flow) and share it in a channel or thread."""
    check_write(
        WriteIntent(f"upload {path.name}", channel or "Slack", Consequence.EXTERNAL),
        dry_run=False,
        confirmed=confirm,
    )
    slack = client.Slack(config.token(identity))
    get_output().result(
        client.upload(
            slack, path, channel=channel, title=title, comment=comment, thread_ts=thread_ts
        )
    )


@app.command("mcp")
def mcp() -> None:
    """Serve the reading methods as MCP tools on stdio. Nothing it offers writes."""
    from slackctl.mcp_server import serve

    serve()


ROOT_SWITCHES = frozenset({"--json", "--quiet"})


def route(argv: list[str]) -> list[str]:
    """A first word that is not one of our commands is a Slack method."""
    import typer.main

    head = 0
    while head < len(argv) and argv[head] in ROOT_SWITCHES:
        head += 1
    if head >= len(argv) or argv[head].startswith("-"):
        return argv
    known = set(getattr(typer.main.get_command(app), "commands", {}))
    if argv[head] in known:
        return argv
    return [*argv[:head], "api", "call", *argv[head:]]


def main() -> None:
    from opscore.cli import run as run_app

    sys.argv[1:] = route(sys.argv[1:])
    run_app(app)
