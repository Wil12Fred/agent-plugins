"""``gitlabctl`` — the whole GitLab REST API v4, by its own operation names.

gitlabctl api list merge requests notes --writes
gitlabctl get-api-v4-projects-id-merge-requests --id group/project --state opened --paginate
gitlabctl api request GET /user
gitlabctl repos --group my-group --workspace ~/src
gitlabctl reviews --since 2026-01-01
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import typer
from opscore.errors import ValidationError
from opscore.output import get_output

from gitlabctl import endpoints, work
from gitlabctl import project as project_module

app = typer.Typer(
    name="gitlabctl",
    help=(
        "The whole GitLab REST API v4: `gitlabctl <operation> --param value`; `api list` finds "
        "one, `api request METHOD /path` sends anything. Plus `repos` and `reviews`."
    ),
    no_args_is_help=True,
)
api = typer.Typer(
    help="Every GitLab REST v4 operation, from GitLab's OpenAPI document.", no_args_is_help=True
)
app.add_typer(api, name="api")

_PASS = {"ignore_unknown_options": True, "allow_extra_args": True}
FORMATS = ("table", "markdown")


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


def reader() -> endpoints.Reader:
    """The reads `repos` and `reviews` make: one client for the whole command. Tests replace
    it with a fake GitLab."""
    return endpoints.reader()


@app.command("repos")
def repos(
    group: Annotated[
        list[str] | None,
        typer.Option("--group", help="A group's path or id; repeat it. Subgroups included."),
    ] = None,
    workspace: Annotated[
        Path | None,
        typer.Option("--workspace", help="Where clones live: says which projects have one."),
    ] = None,
    include_archived: Annotated[
        bool, typer.Option("--include-archived", help="Archived projects too.")
    ] = False,
    output_format: Annotated[
        str, typer.Option("--format", help="table (default) or markdown.")
    ] = "table",
) -> None:
    """Every project of some groups (with subgroups), and whether a clone exists locally.

    A clone is a git directory directly under the workspace named like the project's path,
    compared without case. Defaults: [repos] groups and workspace in .gitlabctl.toml.
    """
    if output_format not in FORMATS:
        raise ValidationError(f"--format is table or markdown, not {output_format!r}")
    settings = project_module.load()
    groups = list(group or settings.groups)
    chosen = workspace or (Path(settings.workspace) if settings.workspace else None)
    rows = work.repos(
        reader(),
        groups,
        workspace=chosen.expanduser() if chosen else None,
        include_archived=include_archived,
    )
    columns = ["project", "default_branch", "archived", "ssh_url"]
    if chosen is not None:
        columns.insert(1, "cloned")
    out = get_output()
    title = f"{len(rows)} project(s) in {', '.join(groups)}"
    if output_format == "markdown" and not out.json_mode:
        out.result(rows, human=work.markdown(rows, columns))
    else:
        out.table(rows, columns=columns, title=title)


@app.command("reviews")
def reviews(
    since: Annotated[str, typer.Option("--since", help="First day, YYYY-MM-DD (included).")],
    until: Annotated[
        str | None, typer.Option("--until", help="Last day, YYYY-MM-DD (included).")
    ] = None,
    ticket_pattern: Annotated[
        str | None,
        typer.Option(
            "--ticket-pattern",
            help="A regex for ticket keys in title, branch and description. No default.",
        ),
    ] = None,
) -> None:
    """The merge requests the token's user reviewed: commented on or approved, not authored.

    Rebuilt from the user's contribution events, so it reaches back as far as GitLab keeps
    them. Default pattern: [reviews] ticket_pattern in .gitlabctl.toml; without one, no
    tickets are extracted.
    """
    start = work.day(since, "--since")
    end = work.day(until, "--until") if until else None
    settings = project_module.load()
    pattern, source = (
        (ticket_pattern, "--ticket-pattern")
        if ticket_pattern
        else (
            settings.ticket_pattern,
            f"{settings.source}: [reviews] ticket_pattern",
        )
    )
    out = get_output()
    found = work.reviews(
        reader(), since=start, until=end, pattern=work.ticket_regex(pattern, source), warn=out.warn
    )
    if out.json_mode:
        out.result(found)
        return
    rows = [
        {**r, "tickets": ", ".join(r["tickets"]), "actions": ", ".join(r["actions"])}
        for r in found["merge_requests"]
    ]
    out.table(
        rows,
        columns=["project", "iid", "state", "actions", "last_activity", "tickets", "title", "url"],
        title=f"{found['count']} merge request(s) reviewed by {found['user']}",
    )


@app.command("mcp")
def mcp() -> None:
    """Serve the reading operations as MCP tools on stdio. Nothing it offers writes."""
    from gitlabctl.mcp_server import serve

    serve()


@api.command("list")
def api_list(
    text: Annotated[str, typer.Argument(help="Words to look for: name, path, summary, tag.")] = "",
    writes: Annotated[bool, typer.Option("--writes", help="Only operations that write.")] = False,
) -> None:
    """The operations, filtered by words."""
    from opscore import apigateway as gw

    every = endpoints.catalog().search(text)
    found = [op for op in every if not writes or not endpoints.reads(op.method)]
    get_output().result({"count": len(found), "operations": list(gw.describe(found))})


@api.command("describe")
def api_describe(
    name: Annotated[str, typer.Argument(help="get-api-v4-user, or getApiV4User.")],
) -> None:
    """An operation's method, path, parameters and body fields."""
    op = endpoints.catalog().get(name)
    get_output().result({**op.view(), "reads": endpoints.reads(op.method)})


@api.command("call", context_settings=_PASS)
def api_call(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="The operation: get-api-v4-user.")],
) -> None:
    """Run an operation: `--param value`, body by `-f k=v`/`-F k=v` or `--input file`.

    Same as `gitlabctl <operation> …`. Reserved: --dry-run, --paginate,
    --confirm-prod-write (every write needs it).
    """
    endpoints.run_operation(name, list(ctx.args))


@api.command("request", context_settings=_PASS)
def api_request(
    ctx: typer.Context,
    method: Annotated[str, typer.Argument(help="GET, HEAD, POST, PUT, PATCH or DELETE.")],
    path: Annotated[str, typer.Argument(help="Under /api/v4: /user, /projects/1/issues.")],
) -> None:
    """Any request by method and path, described or not; query as `--name value`."""
    endpoints.run_request(method, path, list(ctx.args))


@api.command("spec")
def api_spec(
    refresh: Annotated[bool, typer.Option("--refresh", help="Download it again now.")] = False,
) -> None:
    """Where the description is cached, its version, and how many operations it has."""
    found = endpoints.catalog(refresh=refresh)
    document = endpoints.cache_dir() / f"{endpoints.SOURCE.key}.json"
    writes = sum(1 for op in found.items if not endpoints.reads(op.method))
    get_output().result(
        {
            "api": found.label,
            "version": endpoints.spec_version(),
            "operations": len(found.items),
            "writes": writes,
            "url": endpoints.SOURCE.url,
            "cache": str(document),
        }
    )


ROOT_SWITCHES = frozenset({"--json", "--quiet"})


def route(argv: list[str]) -> list[str]:
    """A first word that is not one of our commands is an API operation.

    ``gitlabctl get-api-v4-user`` becomes ``gitlabctl api call get-api-v4-user``. Our own
    commands always win a name.
    """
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
    from opscore.cli import run

    sys.argv[1:] = route(sys.argv[1:])
    run(app)
