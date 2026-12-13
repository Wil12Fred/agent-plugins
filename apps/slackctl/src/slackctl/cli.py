"""``slackctl`` — any Slack Web API method, by its own name.

slackctl conversations.history --channel C123 --limit 50 --paginate
slackctl chat.update --channel C123 --ts 1712.0001 --text "fixed" --confirm-prod-write
slackctl chat-post-message --channel C123 -F 'blocks=@blocks.json' --confirm-prod-write
slackctl api describe chat.postMessage
slackctl thread https://example.slack.com/archives/C123/p1712345678000100
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore import apigateway as gw
from opscore.errors import ApiError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import get_output

from slackctl import client, config, files, methods, work

app = typer.Typer(
    name="slackctl",
    help="The whole Slack Web API: `slackctl <method> --arg value`; `api list` lists them.",
    no_args_is_help=True,
)
api = typer.Typer(help="Slack's methods: list, describe, call.", no_args_is_help=True)
app.add_typer(api, name="api")

_PASS = {"ignore_unknown_options": True, "allow_extra_args": True}
apps = typer.Typer(help="The Slack apps slackctl can act as.", no_args_is_help=True)
app.add_typer(apps, name="apps")
_AS = Annotated[str, typer.Option("--as", help="Whose token: user or bot.")]
_APP = Annotated[
    str, typer.Option("--app", help="A configured app; else the default one, else the variables.")
]
_CONFIRM = Annotated[bool, typer.Option("--confirm-prod-write", help="Really do it.")]
_DRY = Annotated[bool, typer.Option("--dry-run", help="Say what would happen; change nothing.")]
_LINK = Annotated[str, typer.Argument(help="A message's link, from Slack's 'Copy link'.")]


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


def _as_who(identity: str, acting: str) -> str:
    return f"Slack as {identity}" + (f" of {acting}" if acting else "")


def run(name: str, tokens: list[str]) -> None:
    out = get_output()
    args = gw.parse(tokens)
    asked = args.params.pop("as", [""])[-1]
    named = args.params.pop("app", [""])[-1]
    method = methods.table().get(name)
    identity = config.identity_for(method.name, asked)
    acting = config.chosen(named)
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
        out.result(
            {
                "dry_run": True,
                "method": method.name,
                "as": identity,
                "app": acting or None,
                "args": bag,
            }
        )
        return
    if not method.reads:
        check_write(
            WriteIntent(f"call {method.name}", _as_who(identity, acting), Consequence.EXTERNAL),
            dry_run=False,
            confirmed=args.flags.get("confirm-prod-write") == "true",
        )
    slack = client.Slack(config.token(identity, acting))
    if args.flags.get("paginate") == "true":
        found = client.every_page(slack, method.name, bag)
        if found.get("truncated"):
            key, value = next(iter(found["next"].items()))
            out.warn(f"stopped after {found['pages']} pages; go on with --{key} {value}")
        out.result(found)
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

    Same as `slackctl <method> …`. Reserved: --as, --app, --dry-run, --paginate,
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
    named: _APP = "",
    confirm: _CONFIRM = False,
) -> None:
    """Upload a file (Slack's three-call flow) and share it in a channel or thread."""
    check_write(
        WriteIntent(f"upload {path.name}", channel or "Slack", Consequence.EXTERNAL),
        dry_run=False,
        confirmed=confirm,
    )
    slack = client.Slack(config.token(identity, named))
    get_output().result(
        client.upload(
            slack, path, channel=channel, title=title, comment=comment, thread_ts=thread_ts
        )
    )


# --- what people do every week ------------------------------------------------
@app.command("thread")
def thread(
    link: _LINK,
    with_names: Annotated[
        bool, typer.Option("--names", help="Each author's name: one more read per person.")
    ] = False,
    identity: _AS = "user",
    named: _APP = "",
) -> None:
    """The whole thread a link is in, oldest first, whichever of its messages it points at."""
    slack = client.Slack(config.token(identity, named))
    where = work.place(link)
    found = work.thread(slack, where)
    people = work.names(slack, found) if with_names else {}
    get_output().result(
        {
            "channel": where.channel,
            "count": len(found),
            "messages": [work.shown(m, people) for m in found],
        }
    )


@app.command("download")
def download(
    source: Annotated[str, typer.Argument(help="A message's link, or a file id (F…).")],
    to: Annotated[Path, typer.Option("--to", help="The folder.", file_okay=False)],
    whole: Annotated[bool, typer.Option("--thread", help="The whole thread's files.")] = False,
    max_mb: Annotated[float, typer.Option("--max-mb", help="Skip a larger file.")] = 100.0,
    identity: _AS = "user",
    named: _APP = "",
) -> None:
    """Save a message's files, or its thread's. The token is only ever sent to Slack."""
    token = config.token(identity, named)
    slack = client.Slack(token)
    if re.fullmatch(r"F[A-Z0-9]{6,}", source):
        wanted = [slack.call("files.info", {"file": source}, reads=True)["file"]]
    else:
        wanted = work.files_at(slack, work.place(source), whole_thread=whole)
    rows = files.save(wanted, to.expanduser(), token, limit=int(max_mb * 1_000_000))
    failed = [r for r in rows if "problem" in r]
    if failed and len(failed) == len(rows):
        raise ApiError(
            f"none of the {len(rows)} files was saved",
            body="; ".join(f"{r['name']}: {r['problem']}" for r in failed),
        )
    for row in failed:
        get_output().warn(f"{row['name']}: {row['problem']}")
    get_output().result({"saved": len(rows) - len(failed), "failed": len(failed), "files": rows})


@app.command("find-user")
def find_user(
    text: Annotated[str, typer.Argument(help="An email, an id, or part of a name.")],
    deleted: Annotated[bool, typer.Option("--deleted", help="Deactivated people too.")] = False,
    identity: _AS = "user",
    named: _APP = "",
) -> None:
    """People by email, id or part of a name, whatever the accents and the case."""
    slack = client.Slack(config.token(identity, named))
    get_output().result(_whole(work.find_user(slack, text, deleted=deleted)))


@app.command("find-channel")
def find_channel(
    text: Annotated[str, typer.Argument(help="Part of the channel's name.")],
    archived: Annotated[bool, typer.Option("--archived", help="Archived ones too.")] = False,
    identity: _AS = "user",
    named: _APP = "",
) -> None:
    """Channels this token can see, by part of their name."""
    slack = client.Slack(config.token(identity, named))
    get_output().result(_whole(work.find_channel(slack, text, archived=archived)))


def _whole(found: dict[str, Any]) -> dict[str, Any]:
    if found.get("truncated"):
        get_output().warn("the listing was cut at 100 pages: somebody may be missing")
    return found


@app.command("dm")
def dm(
    to: Annotated[str, typer.Argument(help="An email, an id, or a name only one person has.")],
    text: Annotated[str, typer.Argument(help="The message; - reads it from stdin.")],
    identity: _AS = "user",
    named: _APP = "",
    dry_run: _DRY = False,
    confirm: _CONFIRM = False,
) -> None:
    """Write to one person. A name several people have sends nothing and lists them."""
    acting = config.chosen(named)
    slack = client.Slack(config.token(identity, acting))
    body = _read("-") if text == "-" else text
    if not body.strip():
        raise ValidationError("the message is empty")
    who = work.recipient(slack, to)
    intent = WriteIntent(
        f"write to {who['name']} ({who['id']})", _as_who(identity, acting), Consequence.EXTERNAL
    )
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result({"dry_run": True, "to": who, "text": body})
        return
    get_output().result({"to": who, **work.send_dm(slack, str(who["id"]), body)})


@app.command("purge")
def purge(
    channel: Annotated[str, typer.Argument(help="The channel's id.")],
    expect: Annotated[
        int | None, typer.Option("--expect", help="How many the rehearsal said.")
    ] = None,
    named: _APP = "",
    dry_run: _DRY = False,
    confirm: _CONFIRM = False,
) -> None:
    """Delete what the app and the person wrote in a channel, threads included. For good.

    Other people's messages are never touched. Rehearse with --dry-run, then repeat with the
    number it gave: `--expect N --confirm-prod-write`.
    """
    acting = config.chosen(named)
    tokens = [t for t in (config.find(i, acting) for i in config.READERS) if t]
    if not tokens:
        config.token("bot", acting)  # raises, saying what to set
    authors = [work.Author.of(client.Slack(t)) for t in tokens]
    found = work.written(authors[0].slack, channel, authors)
    count = len(found["mine"])
    if found.get("truncated"):
        get_output().warn("the channel is longer than 100 pages: repeat it for the rest")
    intent = WriteIntent(f"delete {count} messages", channel, Consequence.EXTERNAL)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result(
            {"dry_run": True, "channel": channel, "delete": count, "leave": found["others"]}
        )
        return
    get_output().result({"channel": channel, **work.purge(channel, found, expect)})


# --- the apps -----------------------------------------------------------------
@apps.command("list")
def apps_list() -> None:
    """Each configured app and which of its tokens are set. Never a token."""
    get_output().result({"file": str(config.path()), "apps": config.status()})


@apps.command("example")
def apps_example() -> None:
    """A commented configuration file for several apps."""
    print(config.EXAMPLE, end="")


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
