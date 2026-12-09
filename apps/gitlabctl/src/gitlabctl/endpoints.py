"""Every GitLab REST v4 operation, from GitLab's published OpenAPI document.

    gitlabctl get-api-v4-projects-id-merge-requests --id group/project --state opened --paginate
    gitlabctl api describe post-api-v4-projects-id-merge-requests-merge-request-iid-notes
    gitlabctl api request GET /user

The document is ``doc/api/openapi/openapi_v3.yaml`` in GitLab's own repository, generated from
the API's definitions. It is YAML; it is read once and cached as JSON. Whatever it lacks still
works by method and path (``api request``).

Reads and writes are told apart by the HTTP method alone: GET and HEAD read, everything else
writes and needs ``--confirm-prod-write``. A write is never repeated.

GitLab pages with ``page``/``per_page`` and says where the next page is in the ``X-Next-Page``
header, or, for keyset pagination, in a ``Link: <…>; rel="next"`` header.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from opscore import apigateway as gw
from opscore.errors import ApiError, GuardError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import get_output
from opscore.rest import Call, Response, Rest, scrub

from gitlabctl import config

SPEC_URL = "https://gitlab.com/gitlab-org/gitlab/-/raw/master/doc/api/openapi/openapi_v3.yaml"
SOURCE = gw.Source("rest-v4", SPEC_URL, "the GitLab REST API v4")
PREFIX = "/api/v4"
READ_METHODS = frozenset({"GET", "HEAD"})
PER_PAGE = "100"
MAX_PAGES = 500
"""50 000 items at 100 a page: a listing longer than that is a query to narrow, not to page."""
PARAMETER_FLAGS = ("version", "api")
"""Reserved by the shared parser for products with several documents; GitLab has one, and
some of its operations take a ``version`` parameter."""
TEXT_TYPES = ("text/", "application/x-yaml", "application/yaml", "application/xml")


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "gitlabctl" / "openapi"


def _download_yaml(url: str) -> bytes:
    """The document as JSON bytes: GitLab publishes YAML, the shared cache holds JSON."""
    import httpx
    import yaml  # type: ignore[import-untyped]  # pyyaml ships no annotations

    answer = httpx.get(url, timeout=180, follow_redirects=True)
    answer.raise_for_status()
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # the C one is 40 times faster
    parsed = yaml.load(answer.content, Loader=loader)  # noqa: S506 - a safe loader
    return json.dumps(parsed, default=str).encode()


def catalog(*, refresh: bool = False, fetch: gw.Fetch = _download_yaml) -> gw.Catalog:
    return gw.load(SOURCE, cache_dir(), refresh=refresh, fetch=fetch)


def spec_version() -> str | None:
    """``info.version`` of the cached document: the GitLab release it describes."""
    try:
        found = json.loads((cache_dir() / f"{SOURCE.key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = (found.get("info") or {}).get("version") if isinstance(found, dict) else None
    return str(version) if version is not None else None


def reads(method: str) -> bool:
    """REST: the method decides. GitLab names every operation after its method, so a name
    never makes a POST a read."""
    return method.upper() in READ_METHODS


# --- paths ------------------------------------------------------------------
_UNSAFE = re.compile(r"[\x00-\x20\x7f?#\\]")


def api_path(path: str) -> str:
    """``/user`` → ``/api/v4/user``: a path under the API, and nowhere else.

    The path is joined to the configured host, so it may not carry a host of its own
    (``//other``, ``https://…``), climb out of the API (a ``..`` segment, encoded or not), or
    hide a query or fragment that would change what it means.

    Raises:
        ValidationError: any of the above.
    """
    if not path.startswith("/"):
        raise ValidationError(
            f"the path starts with /: {path!r}", detail="relative to /api/v4, e.g. /user"
        )
    if path.startswith("//") or "://" in path:
        raise ValidationError(
            "the path cannot name a host", detail="the host is GITLAB_HOST; pass /api/v4's path"
        )
    if _UNSAFE.search(path):
        raise ValidationError(
            "the path has a space, control character, backslash, ? or #",
            detail="query parameters go as --name value",
        )
    decoded = path
    for _ in range(3):  # %252e%252e is %2e%2e is ..
        decoded = unquote(decoded)
    if any(segment in {".", ".."} for segment in re.split(r"[/\\]", decoded)):
        raise ValidationError("the path cannot have a . or .. segment", detail=path)
    if path == PREFIX or path.startswith(PREFIX + "/"):
        path = path[len(PREFIX) :] or "/"
    return PREFIX + path


# --- the client -------------------------------------------------------------
def rest(settings: config.GitLabConfig | None = None) -> Rest:
    """The client every call goes through. Tests replace it with one on a fake transport."""
    found = settings or config.load()
    return Rest(
        found.base_url,
        headers={"PRIVATE-TOKEN": found.token},
        secrets=(found.token,),
        timeout=60.0,
    )


def decode(answer: Response, method: str, hidden: tuple[str, ...]) -> Any:
    """JSON as data; text as text (a raw file, a job log); anything else is not printed."""
    kind = answer.headers.get("content-type", "").split(";")[0].strip().lower()
    text = answer.content.decode("utf-8", "replace")
    if method == "HEAD":
        return {
            "status": answer.status,
            "headers": {k: v for k, v in answer.headers.items() if k != "set-cookie"},
        }
    if not text.strip():
        return {}
    if "json" in kind or not kind:
        try:
            return json.loads(text)
        except ValueError:
            if "json" in kind:
                raise ApiError("GitLab answered JSON that does not parse") from None
    if kind.startswith(TEXT_TYPES) or not kind:
        return scrub(text, hidden)
    raise ApiError(
        f"GitLab answered {kind}, {len(answer.content)} bytes: not printed",
        body="a binary download; fetch it with a tool that writes files",
    )


def next_call(call: Call, answer: Response, base_url: str) -> Call | None:
    """The call for the following page, or ``None`` at the end.

    ``X-Next-Page`` (offset pagination) is empty on the last page. A ``Link`` header's
    ``rel="next"`` (keyset pagination) is a whole URL: only its query is taken, and only when
    it names the same host and path, so a header cannot send the token elsewhere.
    """
    following = answer.headers.get("x-next-page", "").strip()
    if following:
        if not following.isdigit():
            raise ApiError(f"X-Next-Page is not a page number: {following[:40]!r}")
        return gw.with_params(call, page=following)
    for part in answer.headers.get("link", "").split(","):
        match = re.match(r"\s*<([^>]*)>\s*;(.*)", part)
        if not match or not re.search(r'rel="?next"?', match.group(2)):
            continue
        target, base = urlsplit(match.group(1)), urlsplit(base_url)
        if (target.scheme, target.netloc.lower()) != (base.scheme, base.netloc.lower()) or (
            unquote(target.path) != unquote(call.path)
        ):
            raise ApiError(
                "the next page's link points somewhere else; not followed",
                body=f"expected {call.path} on {base.netloc}",
            )
        params: dict[str, str | list[str]] = {}
        for key, value in parse_qsl(target.query, keep_blank_values=True):
            held = params.get(key)
            params[key] = (
                value if held is None else [*([held] if isinstance(held, str) else held), value]
            )
        return Call(call.method, call.path, call.what, params=params, headers=call.headers)
    return None


def every_page(
    client: Rest,
    first: Call,
    *,
    limit: int = MAX_PAGES,
    warn: Callable[[str], None] | None = None,
) -> Any:
    """Every page of a listing, joined into one list. An answer that is not a list is
    returned as it is (one object has no pages)."""
    call = first if "per_page" in first.params else gw.with_params(first, per_page=PER_PAGE)
    answer = client.exchange(call)
    data = decode(answer, call.method, client.secrets)
    if not isinstance(data, list):
        return data
    joined = list(data)
    count = 1
    while True:
        following = next_call(call, answer, client.base_url)
        if following is None or following == call:
            break
        if count >= limit:
            (warn or get_output().warn)(
                f"stopped after {limit} pages ({len(joined)} items); narrow the query"
            )
            break
        call = following
        answer = client.exchange(call)
        page = decode(answer, call.method, client.secrets)
        if not isinstance(page, list):
            raise ApiError(f"page {count + 1} of {call.what} is not a list")
        joined.extend(page)
        count += 1
    return joined


def send(made: Call, *, paginate: bool = False, client: Rest | None = None) -> Any:
    """Send one call (or every page of it) and decode the answer."""
    found = client or rest()
    if paginate:
        return every_page(found, made)
    return decode(found.exchange(made), made.method, found.secrets)


Reader = Callable[[Call, bool], Any]
"""Sends a GET; ``True`` follows every page and joins them."""


def reader() -> Reader:
    """A sender of reads that loads the host and token once, on its first request.

    ``repos`` and ``reviews`` make a request per group or per merge request, some at once; a
    keyring lookup per request would start a process each time. A call that writes is refused:
    nothing that takes a reader may write.
    """
    held: list[Rest] = []
    lock = threading.Lock()

    def send_read(made: Call, paginate: bool) -> Any:
        if not reads(made.method):
            raise GuardError(f"{made.method} {made.path} writes; this only reads")
        with lock:
            if not held:
                held.append(rest())
        return send(made, paginate=paginate, client=held[0])

    return send_read


# --- the gate ---------------------------------------------------------------
def execute(
    made: Call,
    *,
    paginate: bool = False,
    dry_run: bool = False,
    confirmed: bool = False,
) -> Any:
    """Send ``made`` and return the answer; a rehearsal returns the request instead.

    A write is refused unless ``confirmed`` (``--confirm-prod-write``). The command line
    reaches GitLab through here and nowhere else; the MCP server never sends a write at all.
    """
    is_read = reads(made.method)
    if paginate and not is_read:
        raise ValidationError(
            f"--paginate is for reads; {made.what} writes",
            detail="paging repeats a call, and a write must be sent once",
        )
    if dry_run:
        return {"dry_run": True, "request": made.view()}
    if not is_read:
        settings = config.load()
        check_write(
            WriteIntent(f"{made.method} {made.path}", settings.host, Consequence.EXTERNAL),
            dry_run=False,
            confirmed=confirmed,
        )
        return send(made, client=rest(settings))
    return send(made, paginate=paginate)


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).expanduser().read_text(encoding="utf-8")


def arguments(tokens: list[str]) -> gw.Arguments:
    """The shared parser, with ``--version`` given back to the operations that take it."""
    args = gw.parse(tokens)
    for name in PARAMETER_FLAGS:
        if name in args.flags:
            args.params.setdefault(name, []).append(args.flags.pop(name))
    return args


def operation_call(name: str, args: gw.Arguments, found: gw.Catalog | None = None) -> Call:
    op = (found or catalog()).get(name)
    return gw.call(op, args, gw.body(args, read=_read))


def request_call(method: str, path: str, args: gw.Arguments) -> Call:
    made = gw.raw_call(method, api_path(path), args, gw.body(args, read=_read))
    return made


def perform(made: Call, args: gw.Arguments) -> None:
    get_output().result(
        execute(
            made,
            paginate=args.flags.get("paginate") == "true",
            dry_run=args.flags.get("dry-run") == "true",
            confirmed=args.flags.get("confirm-prod-write") == "true",
        )
    )


def run_operation(name: str, tokens: list[str]) -> None:
    """``gitlabctl <operation> --param value …``."""
    args = arguments(tokens)
    perform(operation_call(name, args), args)


def run_request(method: str, path: str, tokens: list[str]) -> None:
    """``gitlabctl api request METHOD /path``: anything, described or not."""
    args = arguments(tokens)
    perform(request_call(method, path, args), args)
