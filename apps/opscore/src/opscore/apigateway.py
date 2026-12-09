"""Every operation of an API, from its published description, as a command.

A hand-written client covers what its author needed, and the next request is always the one
it lacks. A gateway covers the whole API instead: it reads the vendor's OpenAPI document and
turns each operation into something a command line can call, with the API's own names.

* an operation is named by its ``operationId`` in kebab case (``addComment`` →
  ``add-comment``); the ``operationId`` itself is accepted too;
* a parameter is passed under the API's name: ``--issueIdOrKey SP-1``;
* the body is built from fields (``-f key=value``, ``-F key=<typed>``) or read whole
  (``--input file``), the way ``gh api`` does it;
* a method and a path work without the document: ``request POST /v1/message``.

Nothing here names a vendor. A product gives the documents (:class:`Source`), how it
authenticates, and how its pages continue (:data:`Pager`).
"""

from __future__ import annotations

import json
import re
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from opscore.errors import NotFoundError, ValidationError
from opscore.rest import Call

METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
READ_VERBS = ("get", "search", "find", "list", "match", "evaluate", "count", "lookup", "check")
"""An operation named for reading is a read even when it is a POST (a search with a body)."""

RESERVED = frozenset(
    {"field", "raw-field", "input", "dry-run", "confirm-prod-write", "paginate", "version", "api"}
)
CREDENTIAL_HEADERS = frozenset({"authorization", "proxy-authorization", "cookie"})
"""Header parameters a caller may never set: the product's own credential goes there."""


def _credential(p: Param) -> bool:
    """A header the gateway fills itself. Never asked for, even where declared required: some
    operations declare their own credential header, which a caller must not supply."""
    return p.location == "header" and p.name.lower() in CREDENTIAL_HEADERS


# --- the description --------------------------------------------------------
@dataclass(frozen=True)
class Param:
    name: str
    location: str
    """``path``, ``query`` or ``header``."""
    required: bool = False
    kind: str = "string"
    description: str = ""
    many: bool = False
    """An array: the value may be repeated or comma-separated."""


@dataclass(frozen=True)
class Operation:
    name: str
    """The command: ``operationId`` in kebab case."""
    operation_id: str
    method: str
    path: str
    summary: str = ""
    params: tuple[Param, ...] = ()
    body: tuple[str, ...] = ()
    """The body's content types; empty when the operation takes none."""
    body_required: bool = False
    body_fields: tuple[tuple[str, str, bool], ...] = ()
    """Top-level body properties: name, type, required."""
    deprecated: bool = False
    tags: tuple[str, ...] = ()

    @property
    def reads(self) -> bool:
        return self.method == "GET" or kebab(self.operation_id).split("-")[0] in READ_VERBS

    @property
    def json_body(self) -> bool:
        return not self.body or any("json" in kind or kind == "*/*" for kind in self.body)

    def param(self, name: str) -> Param | None:
        return next((p for p in self.params if p.name == name), None)

    def view(self) -> dict[str, Any]:
        shown: dict[str, Any] = {
            "name": self.name,
            "operation_id": self.operation_id,
            "method": self.method,
            "path": self.path,
            "summary": self.summary,
            "reads": self.reads,
        }
        if self.deprecated:
            shown["deprecated"] = True
        shown["params"] = [
            {
                "name": p.name,
                "in": p.location,
                "type": f"{p.kind}[]" if p.many else p.kind,
                "required": p.required,
                "description": p.description,
            }
            for p in self.params
        ]
        if self.body:
            shown["body"] = {
                "content": list(self.body),
                "required": self.body_required,
                "fields": [{"name": n, "type": k, "required": r} for n, k, r in self.body_fields],
            }
        return shown


def kebab(identifier: str) -> str:
    """``addComment`` → ``add-comment``; ``chat.postMessage`` → ``chat-post-message``."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", identifier)
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1-\2", spaced)
    return re.sub(r"[^a-z0-9]+", "-", spaced.lower()).strip("-")


def _resolve(document: Mapping[str, Any], node: Any) -> Any:
    """Follow a local ``$ref`` (``#/components/...``), once per level."""
    seen = 0
    while isinstance(node, Mapping) and "$ref" in node and seen < 20:
        ref = str(node["$ref"])
        if not ref.startswith("#/"):
            return {}
        target: Any = document
        for part in ref[2:].split("/"):
            target = (
                target.get(part.replace("~1", "/").replace("~0", "~"), {})
                if isinstance(target, Mapping)
                else {}
            )
        node, seen = target, seen + 1
    return node


def _schema_kind(document: Mapping[str, Any], schema: Any) -> tuple[str, bool]:
    schema = _resolve(document, schema) or {}
    if schema.get("type") == "array":
        item = _resolve(document, schema.get("items") or {}) or {}
        return str(item.get("type") or "object"), True
    return str(schema.get("type") or "object"), False


def _param(document: Mapping[str, Any], raw: Any) -> Param | None:
    found = _resolve(document, raw)
    if not isinstance(found, Mapping) or found.get("in") not in {"path", "query", "header"}:
        return None
    # Swagger 2 keeps the type on the parameter; OpenAPI 3 in its schema.
    kind, many = _schema_kind(document, found.get("schema") or found)
    return Param(
        name=str(found["name"]),
        location=str(found["in"]),
        required=bool(found.get("required")) or found.get("in") == "path",
        kind=kind,
        description=" ".join(str(found.get("description") or "").split())[:300],
        many=many,
    )


def _body(
    document: Mapping[str, Any], raw: Mapping[str, Any], params: Sequence[Any]
) -> tuple[tuple[str, ...], bool, tuple[tuple[str, str, bool], ...]]:
    request = _resolve(document, raw.get("requestBody")) or {}
    content = request.get("content") or {}
    schema: Any = None
    kinds = tuple(content)
    if content:
        first = next((v for k, v in content.items() if "json" in k), next(iter(content.values())))
        schema = (first or {}).get("schema")
    else:  # Swagger 2: a body parameter, or form fields
        for item in params:
            found = _resolve(document, item) or {}
            if found.get("in") == "body":
                kinds, schema = ("application/json",), found.get("schema")
                request = {"required": found.get("required")}
            elif found.get("in") == "formData":
                kinds = kinds or ("application/x-www-form-urlencoded",)
    schema = _resolve(document, schema) or {}
    required = set(schema.get("required") or ())
    fields = tuple(
        (str(name), _schema_kind(document, prop)[0], name in required)
        for name, prop in (schema.get("properties") or {}).items()
    )
    return kinds, bool(request.get("required")), fields


def operations(document: Mapping[str, Any]) -> list[Operation]:
    """Every operation an OpenAPI 3 or Swagger 2 document describes."""
    found: list[Operation] = []
    for path, item in (document.get("paths") or {}).items():
        item = _resolve(document, item) or {}
        shared = list(item.get("parameters") or ())
        for method in METHODS:
            raw = item.get(method)
            if not isinstance(raw, Mapping):
                continue
            listed = [*shared, *(raw.get("parameters") or ())]
            params: dict[tuple[str, str], Param] = {}
            for entry in listed:  # an operation's own parameter overrides the path's
                param = _param(document, entry)
                if param is not None:
                    params[(param.name, param.location)] = param
            operation_id = str(raw.get("operationId") or f"{method}{path}")
            kinds, body_required, body_fields = _body(document, raw, listed)
            found.append(
                Operation(
                    name=kebab(operation_id),
                    operation_id=operation_id,
                    method=method.upper(),
                    path=str(path),
                    summary=" ".join(str(raw.get("summary") or "").split()),
                    params=tuple(params.values()),
                    body=kinds,
                    body_required=body_required,
                    body_fields=body_fields,
                    deprecated=bool(raw.get("deprecated")),
                    tags=tuple(str(t) for t in raw.get("tags") or ()),
                )
            )
    return found


@dataclass(frozen=True)
class Catalog:
    """The operations of one document, found by command name or ``operationId``."""

    label: str
    items: tuple[Operation, ...]
    by_name: Mapping[str, Operation] = field(default_factory=dict)

    @classmethod
    def of(cls, label: str, document: Mapping[str, Any]) -> Catalog:
        items = tuple(operations(document))
        index: dict[str, Operation] = {}
        for op in items:
            index.setdefault(op.name, op)
            index.setdefault(op.operation_id, op)
            index.setdefault(op.operation_id.lower(), op)
        return cls(label, items, index)

    def get(self, name: str) -> Operation:
        found = self.by_name.get(name) or self.by_name.get(kebab(name))
        if found is None:
            near = [op.name for op in self.search(name, limit=5)] or get_close_matches(
                kebab(name), [op.name for op in self.items], n=5, cutoff=0.6
            )
            raise NotFoundError(
                f"{self.label} has no operation {name!r}",
                detail=("closest: " + ", ".join(near)) if near else "list them with `api list`",
            )
        return found

    def search(self, text: str = "", *, limit: int = 0) -> list[Operation]:
        """Operations whose name, path, summary or tag contain every word of ``text``."""
        words = [w for w in re.split(r"[\s\-_./]+", text.lower()) if w]
        hits = [
            op
            for op in self.items
            if all(
                w in f"{op.name} {op.operation_id.lower()} {op.path.lower()} "
                f"{op.summary.lower()} {' '.join(op.tags).lower()}"
                for w in words
            )
        ]
        return hits[:limit] if limit else hits


# --- where documents come from ----------------------------------------------
@dataclass(frozen=True)
class Source:
    """A published API description, cached on this machine."""

    key: str
    """A file-safe name: ``platform-v3``."""
    url: str
    label: str
    max_age_days: int = 30


Fetch = Callable[[str], bytes]


def _download(url: str) -> bytes:
    import httpx

    answer = httpx.get(url, timeout=120, follow_redirects=True)
    answer.raise_for_status()
    return answer.content


def document(
    source: Source,
    cache: Path,
    *,
    refresh: bool = False,
    fetch: Fetch = _download,
    now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """The source's document, downloaded when missing, stale or asked for.

    A stale cache that cannot be refreshed is still used: an old description of an API
    beats none, and the operations it lacks still work by method and path.
    """
    target = cache / f"{source.key}.json"
    cached = _parsed(target)
    stale = cached is None or now() - target.stat().st_mtime > source.max_age_days * 86400
    if refresh or stale:
        try:
            content = fetch(source.url)
            fresh = json.loads(content)
            if not isinstance(fresh, dict):
                raise ValueError("not an object")
        except Exception as exc:
            if cached is None:
                raise ValidationError(
                    f"could not download the description of {source.label}",
                    detail=f"{source.url}: {type(exc).__name__}",
                ) from None
        else:
            cache.mkdir(parents=True, exist_ok=True)
            # One temporary file per writer: two first runs at once must not share one.
            with tempfile.NamedTemporaryFile(
                dir=cache, prefix=f".{source.key}.", suffix=".part", delete=False
            ) as partial:
                partial.write(content)
            Path(partial.name).replace(target)
            return fresh
    return cached or {}


def _parsed(target: Path) -> dict[str, Any] | None:
    """The cached document, or ``None`` when it is missing or does not parse (a torn write)."""
    try:
        found = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def load(
    source: Source,
    cache: Path,
    *,
    refresh: bool = False,
    fetch: Fetch = _download,
    now: Callable[[], float] = time.time,
) -> Catalog:
    """:func:`document`, read as a :class:`Catalog`."""
    return Catalog.of(source.label, document(source, cache, refresh=refresh, fetch=fetch, now=now))


# --- arguments --------------------------------------------------------------
@dataclass
class Arguments:
    """What followed the operation's name on the command line."""

    params: dict[str, list[str]] = field(default_factory=dict)
    fields: list[tuple[str, str, bool]] = field(default_factory=list)
    """``(key, value, typed)``: ``-f`` gives text, ``-F`` a typed value."""
    input: str | None = None
    flags: dict[str, str] = field(default_factory=dict)
    """The reserved options: ``--dry-run``, ``--version``…"""


def parse(tokens: Sequence[str], *, switches: Iterable[str] = ()) -> Arguments:
    """``--name value``, ``--name=value``, ``-f k=v``, ``-F k=v``, ``--input file``.

    ``switches`` take no value (``--dry-run``). A parameter given twice is a list.
    """
    on_off = {"dry-run", "confirm-prod-write", "paginate", *switches}
    found = Arguments()
    items = list(tokens)
    index = 0
    while index < len(items):
        token = items[index]
        index += 1
        option, joined, rest = token.partition("=")
        if option in {"-f", "--raw-field", "-F", "--field"}:
            if joined:
                pair = rest
            elif index < len(items):
                pair = items[index]
                index += 1
            else:
                pair = ""
            if "=" not in pair:
                raise ValidationError(f"{option} needs key=value")
            key, _, value = pair.partition("=")
            found.fields.append((key, value, option in {"-F", "--field"}))
            continue
        if not token.startswith("--") or token == "--":
            raise ValidationError(
                f"unexpected argument {token!r}", detail="parameters are passed as --name value"
            )
        name, has_value, value = token[2:].partition("=")
        if name in on_off:
            if has_value:
                raise ValidationError(f"--{name} takes no value", detail="leave it out for no")
            found.flags[name] = "true"
            continue
        if not has_value:
            if index >= len(items):
                raise ValidationError(f"--{name} needs a value")
            value = items[index]
            index += 1
        if name == "input":
            found.input = value
        elif name in RESERVED:
            found.flags[name] = value
        else:
            found.params.setdefault(name, []).append(value)
    return found


def _typed(value: str, read: Callable[[str], str]) -> Any:
    """``-F`` values: true/false/null, integers, JSON, and ``@file`` for a file's text."""
    if value.startswith("@"):
        return read(value[1:])
    if value in {"true", "false"}:
        return value == "true"
    if value == "null":
        return None
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if value[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _place(body: dict[str, Any], key: str, value: Any) -> None:
    """``a[b][c]=v`` nests; ``a[]=v`` appends; a plain key sets."""
    parts = re.findall(r"[^\[\]]+|\[\]", key) if "[" in key else [key]
    if not parts or not key.split("[")[0]:
        raise ValidationError(f"bad field name {key!r}")
    node: Any = body
    for depth, part in enumerate(parts):
        last = depth == len(parts) - 1
        following = None if last else parts[depth + 1]
        empty: Any = [] if following == "[]" else {}
        if part == "[]":
            if not isinstance(node, list):
                raise ValidationError(f"{key!r} mixes a list and an object")
            if last:
                node.append(value)
            else:
                node.append(empty)
                node = node[-1]
            continue
        if not isinstance(node, dict):
            raise ValidationError(f"{key!r} mixes a list and an object")
        if last:
            node[part] = value
        else:
            node = node.setdefault(part, empty)


def body(args: Arguments, *, read: Callable[[str], str]) -> Any:
    """The request body: ``--input`` whole, or built from the fields; ``None`` if neither."""
    if args.input is not None and args.fields:
        raise ValidationError("pass --input or fields, not both")
    if args.input is not None:
        text = read(args.input)
        try:
            return json.loads(text)
        except ValueError:
            raise ValidationError("--input is not JSON") from None
    if not args.fields:
        return None
    built: dict[str, Any] = {}
    for key, value, typed in args.fields:
        _place(built, key, _typed(value, read) if typed else value)
    return built


def call(op: Operation, args: Arguments, payload: Any = None) -> Call:
    """The request for ``op``: path filled, query and headers placed, body attached.

    Raises:
        ValidationError: a required parameter or body is missing, or a name is unknown.
    """
    unknown = sorted(set(args.params) - {p.name for p in op.params})
    if unknown:
        known = ", ".join(f"--{p.name}" for p in op.params) or "none"
        raise ValidationError(
            f"{op.name} has no parameter {', '.join('--' + u for u in unknown)}",
            detail=f"its parameters: {known}; body fields go in -f/-F",
        )
    missing = [
        f"--{p.name}"
        for p in op.params
        if p.required and p.name not in args.params and not _credential(p)
    ]
    if missing:
        raise ValidationError(f"{op.name} needs {', '.join(missing)}")
    if payload is not None and not op.body:
        raise ValidationError(f"{op.name} takes no body")
    if payload is None and op.body_required:
        raise ValidationError(
            f"{op.name} needs a body",
            detail="pass -f key=value / -F key=value, or --input file.json",
        )
    if payload is not None and not op.json_body:
        raise ValidationError(
            f"{op.name} takes {', '.join(op.body)}, not JSON",
            detail="this gateway sends JSON bodies only; use the product's own command",
        )
    path = op.path
    query: dict[str, str | list[str]] = {}
    headers: dict[str, str] = {}
    for p in op.params:
        values = args.params.get(p.name)
        if values is None:
            continue
        if p.location == "path":
            if len(values) != 1:
                raise ValidationError(f"--{p.name} is one value")
            # Decoded once, then encoded: a value already written encoded (`group%2Frepo`, as
            # some APIs' docs tell people to) is sent as written, not as `group%252Frepo`.
            try:
                plain = unquote(values[0], errors="strict")
            except UnicodeDecodeError:
                # `a%FFb` would otherwise become U+FFFD and name something else.
                raise ValidationError(
                    f"--{p.name} has a %-escape that is not UTF-8: {values[0]!r}"
                ) from None
            if plain in {"", ".", ".."}:
                # A client normalises dot segments: `/comment/..` would reach the issue, and
                # `%2E%2E` decoded is the same segment.
                raise ValidationError(f"--{p.name} cannot be {values[0]!r}")
            path = path.replace("{" + p.name + "}", quote(plain, safe=""))
        elif p.location == "query":
            query[p.name] = values if p.many or len(values) > 1 else values[0]
        else:
            if _credential(p):
                # Declared by some operations; sent, it would replace the configured credential.
                raise ValidationError(
                    f"--{p.name} cannot be passed",
                    detail=f"{op.name} declares a credential of its own in its {p.name} header, "
                    "and this gateway never takes a credential from a caller: it sends the "
                    "configured one",
                )
            headers[p.name] = values[-1]
    return Call(op.method, path, op.name, body=payload, params=query, headers=headers)


def raw_call(method: str, path: str, args: Arguments, payload: Any = None) -> Call:
    """A request by method and path, for what no document describes."""
    verb = method.upper()
    if verb.lower() not in METHODS:
        raise ValidationError(f"unknown method {method!r}", detail=", ".join(METHODS))
    if not path.startswith("/"):
        raise ValidationError("the path starts with /")
    query = {k: (v if len(v) > 1 else v[0]) for k, v in args.params.items()}
    return Call(verb, path, f"{verb} {path}", body=payload, params=query)


# --- pages ------------------------------------------------------------------
Pager = Callable[[Call, Any], "Call | None"]
"""Given a call and its answer, the call for the next page, or ``None`` at the end."""


NOT_RESULTS = frozenset({"warningMessages", "errorMessages", "warnings", "errors", "names"})
"""Lists an answer carries beside its results."""


def items_key(answer: Any) -> str | None:
    """The answer's list of results: the longest list at its top level, messages aside."""
    if not isinstance(answer, Mapping):
        return None
    lists = [(len(v), k) for k, v in answer.items() if isinstance(v, list) and k not in NOT_RESULTS]
    return max(lists)[1] if lists else None


def pages(first: Call, perform: Callable[[Call], Any], pager: Pager, *, limit: int = 100) -> Any:
    """Every page of a listing, its items joined under the first page's list key."""
    answer = perform(first)
    key = items_key(answer)
    if key is None:
        return answer
    joined = list(answer[key])
    count = 1
    current: Call | None = first
    previous = answer
    while current is not None and count < limit:
        following = pager(current, previous)
        if following is None or following == current:
            break  # the end, or a pager that would ask for the same page again
        current = following
        previous = perform(current)
        joined.extend(previous.get(key) or [] if isinstance(previous, Mapping) else [])
        count += 1
    merged = dict(answer)
    merged[key] = joined
    merged["pages"] = count
    return merged


def with_params(base: Call, **changes: str) -> Call:
    """``base`` with some query parameters replaced."""
    params = dict(base.params)
    params.update(changes)
    return Call(
        base.method, base.path, base.what, body=base.body, params=params, headers=base.headers
    )


def with_body(base: Call, **changes: Any) -> Call:
    """``base`` with some body fields replaced, for an operation that pages in its body."""
    body = {**(base.body if isinstance(base.body, Mapping) else {}), **changes}
    return Call(
        base.method, base.path, base.what, body=body, params=base.params, headers=base.headers
    )


def pages_in_body(op: Operation, *names: str) -> bool:
    """Whether ``op`` takes its paging fields in the body: it declares them there, not as query."""
    query = {p.name for p in op.params if p.location == "query"}
    body = {name for name, _, _ in op.body_fields}
    return not (set(names) & query) and bool(set(names) & body)


def describe(items: Iterable[Operation]) -> Iterator[dict[str, str]]:
    """One line per operation, for a listing."""
    for op in items:
        yield {
            "name": op.name,
            "method": op.method,
            "path": op.path,
            "summary": op.summary[:100],
        }
