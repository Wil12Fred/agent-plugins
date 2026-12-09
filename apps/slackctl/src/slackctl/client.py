"""One Slack Web API call, and the pages after it.

Slack answers HTTP 200 with ``{"ok": false, "error": "..."}`` for most failures, so the
status code says little: the ``ok`` field decides. A 429 carries ``Retry-After``; only a read
waits and repeats, because a write that got no answer may have happened.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from opscore.errors import ApiError, AuthenticationError, UpstreamTimeoutError
from opscore.rest import scrub

from slackctl.methods import valid_name

API = "https://slack.com/api/"
AUTH_ERRORS = frozenset(
    {"not_authed", "invalid_auth", "account_inactive", "token_revoked", "token_expired"}
)
WAIT_LIMIT = 60.0


def form(args: Mapping[str, Any]) -> dict[str, str]:
    """Slack's form encoding: text as is, anything else as JSON (``blocks``, booleans)."""
    out: dict[str, str] = {}
    for key, value in args.items():
        if value is None:
            continue
        out[key] = value if isinstance(value, str) else json.dumps(value)
    return out


Transport = Callable[[str, dict[str, str], dict[str, str]], httpx.Response]


def _post(url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
    return httpx.post(url, headers=headers, data=data, timeout=60, follow_redirects=False)


@dataclass
class Slack:
    token: str
    reads_retry: int = 3
    transport: Transport = _post
    sleep: Callable[[float], None] = time.sleep
    base: str = API
    sent: list[str] = field(default_factory=list)

    def call(self, method: str, args: Mapping[str, Any], *, reads: bool) -> dict[str, Any]:
        """``method`` with ``args``; the decoded answer when ``ok``.

        Raises:
            AuthenticationError: the token is missing a scope or is not valid.
            ApiError: Slack said ``ok: false``, or answered something else.
            UpstreamTimeoutError: no answer.
        """
        valid_name(method)  # the name is joined onto the URL: a `#`, `?` or `/` would move it
        headers = {"Authorization": f"Bearer {self.token}"}
        attempts = 1 + (self.reads_retry if reads else 0)
        for attempt in range(1, attempts + 1):
            self.sent.append(method)
            try:
                answer = self.transport(self.base + method, headers, form(args))
            except httpx.HTTPError as exc:
                if attempt == attempts:
                    raise UpstreamTimeoutError(
                        f"{method}: no answer ({type(exc).__name__})",
                        body=None if reads else "it may have happened: look before repeating",
                    ) from None
                self.sleep(2.0 * attempt)
                continue
            if answer.status_code == 429 and attempt < attempts:
                wait = float(answer.headers.get("Retry-After") or 1)
                self.sleep(min(wait, WAIT_LIMIT))
                continue
            return self._decode(method, answer)
        raise AssertionError("unreachable")  # pragma: no cover

    def _decode(self, method: str, answer: httpx.Response) -> dict[str, Any]:
        text = scrub(answer.text, [self.token])
        try:
            found = answer.json()
        except ValueError:
            raise ApiError(
                f"{method}: HTTP {answer.status_code}, not JSON",
                status_code=answer.status_code,
                body=text[:300],
            ) from None
        if not isinstance(found, dict):
            raise ApiError(f"{method}: an answer that is not an object", body=text[:300])
        if found.get("ok") is True:
            return found
        error = str(found.get("error") or f"HTTP {answer.status_code}")
        hint = {
            k: found[k]
            for k in ("needed", "provided", "warning", "response_metadata")
            if k in found
        }
        detail = json.dumps(hint) if hint else None
        if error in AUTH_ERRORS or error == "missing_scope":
            raise AuthenticationError(f"{method}: {error}", detail=detail)
        raise ApiError(f"{method}: {error}", status_code=answer.status_code, body=detail)


def next_args(args: Mapping[str, Any], answer: Mapping[str, Any]) -> dict[str, Any] | None:
    """Slack pages by cursor (``response_metadata.next_cursor``) or, in search, by page."""
    cursor = (answer.get("response_metadata") or {}).get("next_cursor")
    if cursor:
        return {**args, "cursor": cursor}
    for holder in (answer, *(v for v in answer.values() if isinstance(v, Mapping))):
        paging = holder.get("paging") if isinstance(holder, Mapping) else None
        if isinstance(paging, Mapping) and int(paging.get("page") or 0) < int(
            paging.get("pages") or 0
        ):
            return {**args, "page": str(int(paging["page"]) + 1)}
    return None


def items(answer: Mapping[str, Any]) -> tuple[list[str], list[Any]]:
    """The answer's results and where they sit: top level, or one level down (search)."""
    lists = [(len(v), [k]) for k, v in answer.items() if isinstance(v, list)]
    for key, inner in answer.items():
        if isinstance(inner, Mapping) and key != "response_metadata":
            lists += [(len(v), [key, k]) for k, v in inner.items() if isinstance(v, list)]
    if not lists:
        return [], []
    path = max(lists)[1]
    node: Any = answer
    for part in path:
        node = node[part]
    return path, list(node)


def _at(answer: Mapping[str, Any], path: list[str]) -> list[Any]:
    """The results of a later page, where the first page kept them."""
    node: Any = answer
    for part in path:
        node = node.get(part) if isinstance(node, Mapping) else None
    return list(node) if isinstance(node, list) else []


def every_page(
    slack: Slack, method: str, args: Mapping[str, Any], *, limit: int = 100
) -> dict[str, Any]:
    """Every page of a listing, joined where the first page keeps its results. Reads only."""
    first = slack.call(method, args, reads=True)
    path, joined = items(first)
    if not path:
        return first
    current: Mapping[str, Any] = first
    pages = 1
    following = next_args(args, current)
    while following is not None and pages < limit:
        current = slack.call(method, following, reads=True)
        joined.extend(_at(current, path))
        pages += 1
        following = next_args(following, current)
    merged: dict[str, Any] = json.loads(json.dumps(first))
    node = merged
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = joined
    merged["pages"] = pages
    merged.pop("response_metadata", None)
    return merged


def upload(
    slack: Slack,
    path: Path,
    *,
    channel: str | None,
    title: str | None = None,
    comment: str | None = None,
    thread_ts: str | None = None,
    put: Callable[[str, bytes, str], httpx.Response] | None = None,
) -> dict[str, Any]:
    """A file in three calls, the way Slack asks for it now.

    ``files.getUploadURLExternal`` gives a URL, the bytes go there, and
    ``files.completeUploadExternal`` shares the file (in a channel or thread, or nowhere).
    """
    content = path.read_bytes()
    target = slack.call(
        "files.getUploadURLExternal",
        {"filename": path.name, "length": str(len(content))},
        reads=False,
    )

    def default_put(url: str, data: bytes, name: str) -> httpx.Response:
        return httpx.post(url, files={"file": (name, data)}, timeout=300)

    sent = (put or default_put)(str(target["upload_url"]), content, path.name)
    if sent.status_code != 200:
        raise ApiError(f"the file upload answered HTTP {sent.status_code}")
    share: dict[str, Any] = {
        "files": [{"id": target["file_id"], "title": title or path.name}],
    }
    if channel:
        share["channel_id"] = channel
    if comment:
        share["initial_comment"] = comment
    if thread_ts:
        share["thread_ts"] = thread_ts
    done: dict[str, Any] = slack.call("files.completeUploadExternal", share, reads=False)
    return done
