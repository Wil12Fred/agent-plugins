"""``jiractl`` — read tickets, post ADF comments, attach evidence, transition."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import NotFoundError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import get_output

from jiractl import adf, attachments, config, mentions
from jiractl import project as project_module
from jiractl.client import JiraClient

app = typer.Typer(
    name="jira",
    help=(
        "JIRA: read issues, post ADF comments (markdown in, mentions resolved), attach files. "
        "Any other REST operation by its name: `jiractl api list`."
    ),
    no_args_is_help=True,
)
api = typer.Typer(
    help="Every JIRA REST operation, from Atlassian's OpenAPI documents.", no_args_is_help=True
)
app.add_typer(api, name="api")

_API = Annotated[
    str | None,
    typer.Option("--api", help="platform (default), software or service-desk."),
]
_VERSION = Annotated[
    str | None, typer.Option("--version", help="The platform API version: 3 (default) or 2.")
]
_PASS = {"ignore_unknown_options": True, "allow_extra_args": True}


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


def _summarise(issue: dict[str, Any]) -> dict[str, Any]:
    fields = issue.get("fields", {})
    status = fields.get("status") or {}
    assignee = fields.get("assignee") or {}
    return {
        "key": issue.get("key"),
        "summary": fields.get("summary"),
        "status": status.get("name"),
        "assignee": assignee.get("displayName"),
        "url": config.load().browse(str(issue.get("key"))),
    }


@app.command("get")
def get_issue(
    key: Annotated[str, typer.Argument(help="Issue key, e.g. PROJ-123.")],
    full: Annotated[bool, typer.Option("--full", help="Return every field.")] = False,
) -> None:
    """Fetch one issue."""
    with JiraClient() as client:
        issue = client.get_issue(key)
    get_output().result(issue if full else _summarise(issue))


@app.command("search")
def search(
    jql: Annotated[str | None, typer.Argument(help="JQL query.")] = None,
    limit: Annotated[int, typer.Option("--limit", help="Maximum issues to return.")] = 50,
    profile: Annotated[
        str | None,
        typer.Option("--profile", help="A saved query from .jiractl.toml, instead of JQL."),
    ] = None,
    pending: Annotated[
        bool, typer.Option("--pending", help="Add the profile's `pending` clause.")
    ] = False,
) -> None:
    """Search issues with JQL or a saved profile."""
    if (jql is None) == (profile is None):
        raise ValidationError("pass exactly one of JQL or --profile")
    if profile is not None:
        jql = project_module.load().profile(profile).build(pending=pending)
    elif pending:
        raise ValidationError("--pending requires --profile")
    assert jql is not None

    with JiraClient() as client:
        issues = client.search(jql, limit=limit)
    get_output().table(
        [_summarise(i) for i in issues],
        columns=["key", "status", "assignee", "summary"],
        title=f"{len(issues)} issue(s)",
    )


@app.command("comment")
def comment(
    key: Annotated[str, typer.Argument(help="Issue key to comment on.")],
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Markdown file to convert to ADF and post."),
    ] = None,
    body: Annotated[
        str | None,
        typer.Option("--body", help="Markdown text to post (alternative to --file)."),
    ] = None,
    mention: Annotated[
        list[str] | None,
        typer.Option("--mention", help="Tag someone: alias, name, email or accountId."),
    ] = None,
    attach: Annotated[
        list[Path] | None,
        typer.Option("--attach", help="Upload and embed a file inline in the comment."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Render the ADF without posting.")
    ] = False,
    confirm: Annotated[
        bool, typer.Option("--confirm-prod-write", help="Actually post the comment.")
    ] = False,
) -> None:
    """Post a comment, authored as markdown.

    Mentions are resolved to account ids and prepended; attachments are uploaded and embedded
    as media cards in the body, not just dropped in the attachment panel.
    """
    if (file is None) == (body is None):
        raise ValidationError("pass exactly one of --file or --body")

    markdown = file.read_text(encoding="utf-8") if file else (body or "")
    if file and not file.is_file():
        raise NotFoundError(f"comment file not found: {file}")

    out = get_output()
    with JiraClient() as client:
        people = mentions.resolve_all(client, list(mention or []))
        document = adf.from_markdown(markdown)

        if people:
            greeting: list[dict[str, Any]] = []
            for index, person in enumerate(people):
                if index:
                    greeting.append(adf.text(" "))
                greeting.append(adf.mention(person.account_id, person.mention_text))
            document["content"].insert(0, adf.paragraph(*greeting))

        uploaded: list[attachments.Attachment] = []
        if attach and not dry_run and confirm:
            for path in attach:
                item = attachments.upload(client, key, path)
                uploaded.append(item)
                if item.media_id:
                    document["content"].append(adf.media_card(item.media_id))
                else:
                    out.warn(f"{item.filename} uploaded but has no media id; not embedded inline")

        intent = WriteIntent(consequence=Consequence.EXTERNAL, action="post a comment", target=key)
        if not check_write(intent, dry_run=dry_run, confirmed=confirm):
            out.result(
                {
                    "issue": key,
                    "mentions": [p.as_dict() for p in people],
                    "attachments": [str(p) for p in attach or []],
                    "adf": document,
                }
            )
            return

        created = client.add_comment(key, document)

    out.result(
        {
            "issue": key,
            "comment_id": created.get("id"),
            "url": config.load().browse(key),
            "mentions": [p.as_dict() for p in people],
            "attachments": [a.as_dict() for a in uploaded],
        }
    )


@app.command("comments")
def list_comments(
    key: Annotated[str, typer.Argument(help="Issue key.")],
    limit: Annotated[int, typer.Option("--limit", help="How many comments.")] = 10,
    show_body: Annotated[
        bool, typer.Option("--body", help="Print each comment's text, not just who wrote it.")
    ] = False,
    comment_id: Annotated[
        str | None, typer.Option("--id", help="Only this comment. Implies --body.")
    ] = None,
) -> None:
    """List an issue's comments, and with ``--body`` print what they say.

    The table alone was a trap. Reading a comment meant fetching the raw ADF and
    flattening it by hand, and a hand-rolled walker takes the ``text`` of each
    node — which is exactly where a link is NOT: a URL lives in a ``link`` mark's
    attrs, or in an ``inlineCard``, and a naive walk renders that list item as an
    empty string. It happened: the first of six answers, a URL, arrived as
    a blank bullet and was read as "not answered".

    ``adf.to_markdown`` already resolves links, cards, mentions and emoji. This
    exposes it, so nobody has a reason to write the walker again. Attachments are
    named too — a comment whose content is four screenshots renders as almost
    nothing otherwise.
    """
    with JiraClient() as client:
        items = client.list_comments(key, limit=limit)
    if comment_id:
        items = [c for c in items if str(c.get("id")) == str(comment_id)]
        if not items:
            raise NotFoundError(f"{key} has no comment {comment_id}")
        show_body = True

    if not show_body:
        get_output().table(
            [
                {
                    "id": c.get("id"),
                    "author": (c.get("author") or {}).get("displayName"),
                    "created": c.get("created"),
                }
                for c in items
            ],
            columns=["id", "author", "created"],
            title=f"{key}: {len(items)} comment(s)",
        )
        return

    rendered = [
        {
            "id": c.get("id"),
            "author": (c.get("author") or {}).get("displayName"),
            "created": c.get("created"),
            "body": adf.to_markdown(c.get("body")),
            "attachments": _media_ids(c.get("body")),
        }
        for c in items
    ]
    human = "\n\n".join(
        f"--- {c['id']} · {c['author']} · {str(c['created'])[:16]}"
        + (f" · {len(c['attachments'])} attachment(s)" if c["attachments"] else "")
        + f" ---\n{c['body']}"
        for c in rendered
    )
    get_output().result({"issue": key, "comments": rendered}, human=human)


def _media_ids(node: object) -> list[str]:
    """Every attachment id a comment embeds.

    `to_markdown` drops media on purpose — an id is not an image and rendering it
    as one produces a broken picture in every viewer. But dropping it silently
    makes a comment carrying four screenshots read as empty prose, so the ids are
    reported beside the text instead of inside it.
    """
    found: list[str] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if current.get("type") == "media":
                media_id = (current.get("attrs") or {}).get("id")
                if media_id:
                    found.append(str(media_id))
            stack.extend(current.get("content") or [])
        elif isinstance(current, list):
            stack.extend(current)
    return found


@app.command("transitions")
def list_transitions(key: Annotated[str, typer.Argument(help="Issue key.")]) -> None:
    """List the workflow transitions available on an issue."""
    with JiraClient() as client:
        items = client.transitions(key)
    get_output().table(
        [{"id": t.get("id"), "name": t.get("name")} for t in items],
        columns=["id", "name"],
        title=f"{key}: transitions",
    )


@app.command("transition")
def transition(
    key: Annotated[str, typer.Argument(help="Issue key.")],
    transition_id: Annotated[str, typer.Option("--to", help="Transition id (see `transitions`).")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Do not apply.")] = False,
    confirm: Annotated[
        bool, typer.Option("--confirm-prod-write", help="Actually transition.")
    ] = False,
) -> None:
    """Move an issue through the workflow."""
    intent = WriteIntent(
        consequence=Consequence.EXTERNAL, action=f"transition to {transition_id}", target=key
    )
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result({"issue": key, "transition": transition_id, "applied": False})
        return
    with JiraClient() as client:
        client.transition(key, transition_id)
    get_output().result({"issue": key, "transition": transition_id, "applied": True})


@app.command("assign")
def assign(
    key: Annotated[str, typer.Argument(help="Issue key.")],
    assignee: Annotated[
        str, typer.Option("--assignee", help="Alias, email or accountId of the new owner.")
    ],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Do not apply.")] = False,
    confirm: Annotated[bool, typer.Option("--confirm-prod-write", help="Actually assign.")] = False,
) -> None:
    """Give an existing issue an owner.

    `create` takes `--assignee`, but nothing could re-assign an issue that already
    exists — which is the first step of taking a ticket. The person is
    resolved like a mention (alias, email or accountId) and must match exactly one.
    """
    intent = WriteIntent(
        consequence=Consequence.EXTERNAL, action=f"assign to {assignee}", target=key
    )
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result({"issue": key, "assignee": assignee, "applied": False})
        return
    with JiraClient() as client:
        resolved = mentions.resolve_all(client, [assignee])
        if not resolved:
            raise NotFoundError(f"could not resolve an assignee for {assignee!r}")
        if len(resolved) > 1:
            raise ValidationError(
                f"{assignee!r} matches {len(resolved)} people: "
                + ", ".join(p.mention_text for p in resolved),
                detail="pass the accountId to disambiguate",
            )
        person = resolved[0]
        client.assign(key, person.account_id)
    get_output().result({"issue": key, "assignee": person.as_dict(), "applied": True})


@app.command("whois")
def whois(query: Annotated[str, typer.Argument(help="Alias, display name or email.")]) -> None:
    """Resolve a person to the accountId a mention needs."""
    with JiraClient() as client:
        person = mentions.resolve(client, query)
    get_output().result(person.as_dict())


@app.command("whoami")
def whoami() -> None:
    """Show the account the token belongs to: the one every comment and transition is made as."""
    with JiraClient() as client:
        me = client.myself()
    if not me.get("accountId"):
        raise NotFoundError("JIRA did not return the authenticated account")
    get_output().result(
        {
            "account_id": str(me["accountId"]),
            "display_name": str(me.get("displayName") or ""),
            "email": me.get("emailAddress"),
            "active": me.get("active"),
        }
    )


@app.command("attach")
def attach_file(
    key: Annotated[str, typer.Argument(help="Issue key.")],
    path: Annotated[Path, typer.Argument(help="File to upload.")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Do not upload.")] = False,
    confirm: Annotated[bool, typer.Option("--confirm-prod-write", help="Actually upload.")] = False,
) -> None:
    """Upload a file and report the media id needed to embed it in a comment."""
    intent = WriteIntent(consequence=Consequence.EXTERNAL, action=f"attach {path.name}", target=key)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result({"issue": key, "file": str(path), "uploaded": False})
        return
    with JiraClient() as client:
        uploaded = attachments.upload(client, key, path)
    get_output().result(uploaded.as_dict())


@app.command("attachments")
def list_attachments(key: Annotated[str, typer.Argument(help="Issue key.")]) -> None:
    """List an issue's attachments."""
    with JiraClient() as client:
        items = attachments.list_for_issue(client, key)
    get_output().table(
        items, columns=["attachment_id", "filename", "size", "created"], title=f"{key}"
    )


@app.command("projects")
def list_projects() -> None:
    """List the visible JIRA projects."""
    with JiraClient() as client:
        items = client.projects()
    get_output().table(
        [{"key": p.get("key"), "name": p.get("name")} for p in items],
        columns=["key", "name"],
        title=f"{len(items)} project(s)",
    )


@app.command("adf")
def render_adf(
    file: Annotated[Path, typer.Argument(help="Markdown file to convert.")],
) -> None:
    """Convert markdown to ADF and print it — useful to review before posting."""
    if not file.is_file():
        raise NotFoundError(f"file not found: {file}")
    document = adf.from_markdown(file.read_text(encoding="utf-8"))
    out = get_output()
    if out.json_mode:
        out.result(document)
    else:
        out.result(document, human=json.dumps(document, indent=2, ensure_ascii=False))


@app.command("create")
def create_issue(
    project: Annotated[str, typer.Option("--project", help="Project key, e.g. PROJ.")],
    summary: Annotated[str, typer.Option("--summary", help="Issue title.")],
    assignee: Annotated[
        str,
        typer.Option("--assignee", help="Alias, email or accountId."),
    ],
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Description as markdown; converted to ADF."),
    ] = None,
    body: Annotated[str | None, typer.Option("--body", help="Inline markdown description.")] = None,
    issue_type: Annotated[str, typer.Option("--type", help="Issue type name.")] = "Task",
    field: Annotated[
        list[str] | None,
        typer.Option(
            "--field",
            help="Extra field as name=value, repeatable. The value is parsed as JSON when it "
            "looks like it: --field customfield_10020=[2041] sends a sprint id as an array.",
        ),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Render the fields without creating.")
    ] = False,
    confirm: Annotated[
        bool, typer.Option("--confirm-prod-write", help="Actually create the issue.")
    ] = False,
) -> None:
    """Create an issue, with its description authored as markdown.

    `--project` and `--assignee` are both **required**: an issue created without an
    owner is one nobody picks up. Placement (sprint or backlog) goes through `--field`,
    since the custom field id differs per site.

    JIRA starts every issue at its workflow's first status; `jiractl transition` moves it.

    The description is markdown for the same reason comments are.
    """
    if (file is None) == (body is None):
        raise ValidationError("pass exactly one of --file or --body")
    if file and not file.is_file():
        raise NotFoundError(f"description file not found: {file}")
    markdown = file.read_text(encoding="utf-8") if file else (body or "")

    out = get_output()
    with JiraClient() as client:
        fields: dict[str, Any] = {
            "project": {"key": project},
            "summary": summary,
            "issuetype": {"name": issue_type},
            "description": adf.from_markdown(markdown),
        }
        resolved = mentions.resolve_all(client, [assignee])
        if not resolved:
            raise NotFoundError(f"could not resolve an assignee for {assignee!r}")
        if len(resolved) > 1:
            raise ValidationError(
                f"{assignee!r} matches {len(resolved)} people: "
                + ", ".join(p.mention_text for p in resolved),
                detail="pass the accountId to disambiguate",
            )
        fields["assignee"] = {"accountId": resolved[0].account_id}

        for entry in field or []:
            name, _, value = entry.partition("=")
            if not value:
                raise ValidationError(f"--field expects name=value, got {entry!r}")
            # Sprint is `customfield_10020` and takes an array of ints, not the
            # string "2041" — the one example the help text gives is the one a
            # plain string cannot satisfy. Anything that parses as JSON is sent
            # as JSON; everything else stays a string.
            try:
                fields[name.strip()] = json.loads(value)
            except json.JSONDecodeError:
                fields[name.strip()] = value

        intent = WriteIntent(
            consequence=Consequence.EXTERNAL,
            action=f"create a {issue_type} in {project}",
            target=summary,
        )
        if not check_write(intent, dry_run=dry_run, confirmed=confirm):
            out.result({"fields": fields, "created": False})
            return
        created = client.create_issue(fields)
        browse = f"{client.base_url}/browse/{created.get('key')}" if created.get("key") else None

    out.result({"issue": created.get("key"), "created": True, "url": browse})


@app.command("mcp")
def serve_mcp(
    allow_writes: Annotated[
        bool, typer.Option("--allow-writes", help="Also list the tools that write.")
    ] = False,
) -> None:
    """Serve these commands as MCP tools on stdio; read-only by default."""
    from jiractl.mcp_server import serve

    serve(allow_writes=allow_writes)


@api.command("list")
def api_list(
    text: Annotated[str, typer.Argument(help="Words to look for: name, path, summary.")] = "",
    which: _API = None,
    version: _VERSION = None,
    writes: Annotated[bool, typer.Option("--writes", help="Only operations that write.")] = False,
) -> None:
    """The operations, filtered by words."""
    from opscore import apigateway as gw

    from jiractl import gateway

    found = [
        op for op in gateway.catalog(which, version).search(text) if not writes or not op.reads
    ]
    get_output().result({"count": len(found), "operations": list(gw.describe(found))})


@api.command("describe")
def api_describe(
    name: Annotated[str, typer.Argument(help="add-comment, or addComment.")],
    which: _API = None,
    version: _VERSION = None,
) -> None:
    """An operation's method, path, parameters and body fields."""
    from jiractl import gateway

    get_output().result(gateway.catalog(which, version).get(name).view())


@api.command("call", context_settings=_PASS)
def api_call(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="The operation: add-comment, or addComment.")],
) -> None:
    """Run an operation: `--param value`, body by `-f k=v`/`-F k=v` or `--input file`.

    Same as `jiractl <operation> …`. Reserved: --api, --version, --dry-run, --paginate,
    --confirm-prod-write (every write needs it).
    """
    from jiractl import gateway

    gateway.run_operation(name, list(ctx.args))


@api.command("request", context_settings=_PASS)
def api_request(
    ctx: typer.Context,
    method: Annotated[str, typer.Argument(help="GET, POST, PUT, PATCH or DELETE.")],
    path: Annotated[str, typer.Argument(help="From the site root: /rest/api/3/myself.")],
) -> None:
    """Any request by method and path, described or not; query as `--name value`."""
    from jiractl import gateway

    gateway.run_request(method, path, list(ctx.args))


@api.command("spec")
def api_spec(
    which: _API = None,
    version: _VERSION = None,
    refresh: Annotated[bool, typer.Option("--refresh", help="Download it again now.")] = False,
) -> None:
    """Where the description is cached, and how many operations it has."""
    from jiractl import gateway

    found = gateway.catalog(which, version, refresh=refresh)
    chosen = gateway.source(which, version)
    get_output().result(
        {
            "api": found.label,
            "operations": len(found.items),
            "url": chosen.url,
            "cache": str(gateway.cache_dir() / f"{chosen.key}.json"),
        }
    )


def main() -> None:
    """Console-script entry point.

    The shared runner loads the `.env`, renders our own errors as one envelope,
    and answers a *usage* error under ``--json`` instead of letting Click write
    to stderr and leave stdout empty. See :mod:`opscore.cli`.
    """
    import sys

    from opscore.cli import run

    sys.argv[1:] = route(sys.argv[1:])
    run(app)


ROOT_SWITCHES = frozenset({"--json", "--quiet"})


def route(argv: list[str]) -> list[str]:
    """A first word that is not one of our commands is an API operation.

    ``jiractl add-comment --issueIdOrKey X`` becomes ``jiractl api call add-comment …``.
    Our own commands always win, so ``jiractl comment`` stays the markdown one.
    """
    import typer.main

    head = 0
    while head < len(argv) and argv[head] in ROOT_SWITCHES:
        head += 1
    if head >= len(argv) or argv[head].startswith("-"):
        return argv
    group = typer.main.get_command(app)
    known = set(getattr(group, "commands", {}))
    if argv[head] in known:
        return argv
    return [*argv[:head], "api", "call", *argv[head:]]
