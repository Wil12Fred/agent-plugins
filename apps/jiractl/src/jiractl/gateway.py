"""Every JIRA Cloud REST operation, from Atlassian's published OpenAPI documents.

``jiractl`` has hand-written commands for the common work (comments as markdown, mentions,
attachments). Everything else the API can do goes through here, under the API's own names:

    jiractl add-comment --issueIdOrKey PROJ-1 --input comment.json --confirm-prod-write
    jiractl api describe edit-issue
    jiractl api request GET /rest/api/3/myself

Four documents, chosen with ``--api`` (and ``--version`` for the platform):

========================  =========================================
``platform`` (default)    ``/rest/api/3`` — ``--version 2`` for v2
``software``              ``/rest/agile/1.0`` — boards, sprints, backlog
``service-desk``          ``/rest/servicedeskapi``
========================  =========================================
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from opscore import apigateway as gw
from opscore.errors import ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import get_output
from opscore.rest import Call, Rest

from jiractl import config

DOCS = "https://developer.atlassian.com/cloud/jira"
SOURCES: Mapping[tuple[str, str], gw.Source] = {
    ("platform", "3"): gw.Source(
        "platform-v3", f"{DOCS}/platform/swagger-v3.v3.json", "the JIRA platform REST API v3"
    ),
    ("platform", "2"): gw.Source(
        "platform-v2", f"{DOCS}/platform/swagger.v3.json", "the JIRA platform REST API v2"
    ),
    ("software", "1"): gw.Source(
        "software", f"{DOCS}/software/swagger.v3.json", "the JIRA Software REST API"
    ),
    ("service-desk", "1"): gw.Source(
        "service-desk",
        f"{DOCS}/service-desk/swagger.v3.json",
        "the JIRA Service Management REST API",
    ),
}
DEFAULT_VERSION = {"platform": "3", "software": "1", "service-desk": "1"}


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "jiractl" / "openapi"


def source(api: str | None, version: str | None) -> gw.Source:
    name = api or "platform"
    if name not in DEFAULT_VERSION:
        raise ValidationError(f"unknown --api {name!r}", detail=", ".join(DEFAULT_VERSION))
    chosen = (version or DEFAULT_VERSION[name]).removeprefix("v").split(".")[0]
    found = SOURCES.get((name, chosen))
    if found is None:
        versions = sorted(v for a, v in SOURCES if a == name)
        raise ValidationError(f"--api {name} has no version {version}", detail=", ".join(versions))
    return found


def catalog(
    api: str | None = None, version: str | None = None, *, refresh: bool = False
) -> gw.Catalog:
    return gw.load(source(api, version), cache_dir(), refresh=refresh)


PAGING = ("startAt", "nextPageToken")


def next_page(call: Call, answer: Any, *, in_body: bool = False) -> Call | None:
    """JIRA pages two ways: a ``nextPageToken``, or ``startAt``/``maxResults``/``total``.

    ``in_body``: the operation declares its paging fields in the body (a POST search); most
    take them in the query, POSTs included.
    """
    if not isinstance(answer, Mapping):
        return None
    token = answer.get("nextPageToken")
    if token:
        token = str(token)
        return (
            gw.with_body(call, nextPageToken=token)
            if in_body
            else gw.with_params(call, nextPageToken=token)
        )
    if answer.get("isLast") is True or "startAt" not in answer:
        return None
    key = gw.items_key(answer)
    seen = len(answer.get(key) or []) if key else 0
    start = int(answer.get("startAt") or 0) + seen
    total = answer.get("total")
    if not seen or (isinstance(total, int) and start >= total):
        return None
    return (
        gw.with_body(call, startAt=start) if in_body else gw.with_params(call, startAt=str(start))
    )


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).expanduser().read_text(encoding="utf-8")


def _client() -> Rest:
    from jiractl.client import JiraClient

    with JiraClient() as client:
        auth = client.auth_header
        base = client.base_url
    return Rest(base, headers={"Authorization": auth}, secrets=(auth,), timeout=60.0)


def execute(
    made: Call,
    *,
    reads: bool,
    in_body: bool = False,
    paginate: bool = False,
    dry_run: bool = False,
    confirmed: bool = False,
    output_mode: str = "json",
    output_path: str | None = None,
) -> Any:
    """Send ``made`` and return the answer; a rehearsal returns the request instead.

    A write is refused unless ``confirmed``: the command line's ``--confirm-prod-write``, or
    the MCP server's ``confirm``. Both front ends reach JIRA through here and nowhere else.
    """
    if paginate and not reads:
        raise ValidationError(
            f"paginate is for reads; {made.what} writes",
            detail="paging repeats a call, and a write must be sent once",
        )
    if dry_run:
        return {"dry_run": True, "request": made.view()}
    if not reads:
        site = config.load().site
        check_write(
            WriteIntent(f"{made.method} {made.path}", site, Consequence.EXTERNAL),
            dry_run=False,
            confirmed=confirmed,
        )
    rest = _client()
    if output_mode not in {"json", "binary"}:
        raise ValidationError("output_mode must be json or binary")
    if output_mode == "binary" and not output_path:
        raise ValidationError("output_path is required when output_mode is binary")
    if paginate and output_mode == "binary":
        raise ValidationError("paginate is only supported with output_mode=json")
    if output_mode == "binary":
        response = rest.exchange(made)
        destination = Path(output_path).expanduser()  # type: ignore[arg-type]
        destination.write_bytes(response.content)
        return {
            "saved_to": str(destination),
            "content_type": response.headers.get("content-type"),
            "size": len(response.content),
        }
    answer = (
        gw.pages(made, rest.perform, lambda c, a: next_page(c, a, in_body=in_body))
        if paginate
        else rest.perform(made)
    )
    if output_path:
        destination = Path(output_path).expanduser()
        destination.write_text(
            json.dumps(answer, ensure_ascii=False, default=str), encoding="utf-8"
        )
        return {"saved_to": str(destination), "content_type": "application/json"}
    return answer


def perform(made: Call, args: gw.Arguments, *, reads: bool, in_body: bool = False) -> None:
    """Send ``made`` (or show it, with ``--dry-run``); a write needs ``--confirm-prod-write``."""
    get_output().result(
        execute(
            made,
            reads=reads,
            in_body=in_body,
            paginate=args.flags.get("paginate") == "true",
            dry_run=args.flags.get("dry-run") == "true",
            confirmed=args.flags.get("confirm-prod-write") == "true",
        )
    )


def run_operation(name: str, tokens: list[str]) -> None:
    """``jiractl <operation> --param value …``: one operation of the chosen document."""
    args = gw.parse(tokens)
    op = catalog(args.flags.get("api"), args.flags.get("version")).get(name)
    made = gw.call(op, args, gw.body(args, read=_read))
    perform(made, args, reads=op.reads, in_body=gw.pages_in_body(op, *PAGING))


def run_request(method: str, path: str, tokens: list[str]) -> None:
    """``jiractl api request METHOD /path``: anything, described or not."""
    args = gw.parse(tokens)
    made = gw.raw_call(method, path, args, gw.body(args, read=_read))
    if args.flags.get("paginate") == "true" and made.method != "GET":
        # Undescribed, a POST does not say whether it pages in its body or its query.
        raise ValidationError(
            "--paginate on a raw request is for GET",
            detail="call the operation by name (`jiractl api list`): it knows where it pages",
        )
    perform(made, args, reads=made.method == "GET")
