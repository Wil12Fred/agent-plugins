"""One Slack Web API call, and the pages after it.

Slack answers HTTP 200 with ``{"ok": false, "error": "..."}`` for most failures, so the
status code says little: the ``ok`` field decides. What may be repeated depends on what is known:

* a 429 was refused before anything was done, so a read and a write both wait and go again;
* a connection that never opened sent nothing, so it is tried again too;
* a write that was sent and got no answer may have happened, so it is never repeated.
"""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.cookiejar import CookieJar, DefaultCookiePolicy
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
"""The longest wait a call takes by itself; beyond it, the caller is told how long."""
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def form(args: Mapping[str, Any]) -> dict[str, str]:
    """Slack's form encoding: text as is, anything else as JSON (``blocks``, booleans)."""
    out: dict[str, str] = {}
    for key, value in args.items():
        if value is None:
            continue
        out[key] = value if isinstance(value, str) else json.dumps(value)
    return out


Transport = Callable[[str, dict[str, str], dict[str, str]], httpx.Response]


class Connection:
    """One kept connection, opened on the first call. It keeps no cookie: the token alone says
    who is calling."""

    def __init__(self) -> None:
        self._client: httpx.Client | None = None

    def __call__(self, url: str, headers: dict[str, str], data: dict[str, str]) -> httpx.Response:
        if self._client is None:
            nobody = CookieJar(DefaultCookiePolicy(allowed_domains=[]))
            self._client = httpx.Client(timeout=60, follow_redirects=False, cookies=nobody)
        return self._client.post(url, headers=headers, data=data)


@dataclass
class Slack:
    token: str = field(repr=False)
    retries: int = 3
    transport: Transport = field(default_factory=Connection)
    sleep: Callable[[float], None] = time.sleep
    base: str = API

    def call(self, method: str, args: Mapping[str, Any], *, reads: bool) -> dict[str, Any]:
        """``method`` with ``args``; the decoded answer when ``ok``.

        Raises:
            AuthenticationError: the token is missing a scope or is not valid.
            ApiError: Slack said ``ok: false``, or answered something else.
            UpstreamTimeoutError: no answer.
        """
        valid_name(method)  # the name is joined onto the URL: a `#`, `?` or `/` would move it
        headers = {"Authorization": f"Bearer {self.token}"}
        attempts = 1 + self.retries
        for attempt in range(1, attempts + 1):
            try:
                answer = self.transport(self.base + method, headers, form(args))
            except httpx.HTTPError as exc:
                again = reads or isinstance(exc, NOT_SENT)
                if attempt == attempts or not again:
                    raise UpstreamTimeoutError(
                        f"{method}: no answer ({type(exc).__name__})",
                        body=None if again else "it may have happened: look before repeating",
                    ) from None
                self.sleep(2.0 * attempt)
                continue
            if answer.status_code == 429:
                wait = _retry_after(answer)
                if attempt == attempts or wait > WAIT_LIMIT:
                    raise ApiError(
                        f"{method}: rate limited; Slack asks to wait {wait:g} s",
                        status_code=429,
                        body="nothing was done",
                    )
                self.sleep(wait)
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


def _retry_after(answer: httpx.Response) -> float:
    try:
        return max(float(answer.headers.get("Retry-After") or 1), 1.0)
    except ValueError:
        return 1.0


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


Lists = dict[tuple[str, ...], list[Any]]


def lists(answer: Mapping[str, Any]) -> Lists:
    """Every list of an answer and where it sits: top level, or one level down (search)."""
    found: Lists = {(k,): v for k, v in answer.items() if isinstance(v, list)}
    for key, inner in answer.items():
        if isinstance(inner, Mapping) and key != "response_metadata":
            found |= {(key, k): v for k, v in inner.items() if isinstance(v, list)}
    return found


def _new(rows: list[Any], held: list[Any], path: tuple[str, ...]) -> list[Any]:
    """``rows`` without the messages already held: a thread's pages may repeat its first one.
    Only a conversation's own messages: in a search, two channels can share a timestamp."""
    if path != ("messages",):
        return rows
    seen = {m.get("ts") for m in held if isinstance(m, Mapping)}
    return [m for m in rows if not (isinstance(m, Mapping) and m.get("ts") and m["ts"] in seen)]


def every_page(
    slack: Slack, method: str, args: Mapping[str, Any], *, limit: int = 100
) -> dict[str, Any]:
    """Every page of a listing, each of its lists joined. Reads only.

    At ``limit`` pages it stops, and the answer says so: ``truncated`` is true and ``next`` holds
    the argument (``cursor`` or ``page``) that continues from there.
    """
    first = slack.call(method, args, reads=True)
    following = next_args(args, first)
    repeated = lists(first)
    if following is None and not repeated:
        return first
    merged = copy.deepcopy(first)
    pages, asked = 1, set()
    while following is not None and pages < limit:
        mark = str(following.get("cursor") or following.get("page"))
        if mark in asked:
            raise ApiError(f"{method}: Slack gave the same next page twice, after {pages} pages")
        asked.add(mark)
        current = slack.call(method, following, reads=True)
        pages += 1
        for path, rows in lists(current).items():
            if rows == repeated.get(path):
                continue  # a list that describes the conversation, sent again with every page
            node = merged
            for part in path[:-1]:
                node = node.setdefault(part, {})
            held = node.setdefault(path[-1], [])
            held.extend(_new(rows, held, path))
        following = next_args(following, current)
    merged["pages"] = pages
    merged.pop("response_metadata", None)
    if following is not None:
        merged["truncated"] = True
        key = "cursor" if following.get("cursor") else "page"
        merged["next"] = {key: following[key]}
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
