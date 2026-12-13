"""A message's files on disk. The token goes to Slack's own hosts and nowhere else."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from opscore.errors import ApiError, BridgeError, UpstreamTimeoutError, ValidationError

MAX_HOPS = 5


class OutsideSlack(ValidationError):
    """The file is not served by Slack, so the token is not sent for it."""


class TooLarge(ValidationError):
    """The file is larger than the caller accepts."""



Fetch = Callable[[str, str, int], bytes]


def is_slack_url(url: str) -> bool:
    """True for an https URL on slack.com.

    ``url_private`` of an *external* file (a drive or remote link) is whatever URL its author
    chose; sending a token there gives it away.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (host == "slack.com" or host.endswith(".slack.com"))


def fetch(
    url: str, token: str, limit: int, *, transport: httpx.BaseTransport | None = None
) -> bytes:
    """The bytes at ``url``, at most ``limit``; every redirect is checked before the token goes."""
    try:
        with httpx.Client(timeout=60, follow_redirects=False, transport=transport) as client:
            for _ in range(MAX_HOPS):
                if not is_slack_url(url):
                    raise OutsideSlack("served outside Slack: the token is not sent there")
                headers = {"Authorization": f"Bearer {token}"}
                with client.stream("GET", url, headers=headers) as answer:
                    if answer.is_redirect:
                        url = urljoin(url, answer.headers.get("location", ""))
                        continue
                    if answer.status_code != 200:
                        raise ApiError(f"HTTP {answer.status_code}", status_code=answer.status_code)
                    data = bytearray()
                    for chunk in answer.iter_bytes():
                        data += chunk
                        if len(data) > limit:
                            raise TooLarge(f"larger than {limit / 1_000_000:g} MB")
                    return bytes(data)
    except httpx.HTTPError as exc:
        raise UpstreamTimeoutError(f"no answer ({type(exc).__name__})") from None
    raise ApiError(f"more than {MAX_HOPS} redirects")


def _is_login_page(data: bytes, file: Mapping[str, Any]) -> bool:
    """Slack answers a token without ``files:read`` with its sign-in page and a 200."""
    head = data[:15].lower()
    page = head.startswith((b"<!doctype html", b"<html"))
    return page and "html" not in f"{file.get('mimetype')} {file.get('filetype')}".lower()


def save(
    files: Iterable[Mapping[str, Any]],
    folder: Path,
    token: str,
    *,
    limit: int,
    get: Fetch = fetch,
) -> list[dict[str, Any]]:
    """Each file in ``folder`` as ``<id>-<name>``, or why it is not there. One that fails does
    not stop the rest, and one already there is not fetched again."""
    rows: list[dict[str, Any]] = []
    for file in files:
        key, name = str(file.get("id") or "file"), str(file.get("name") or "unnamed")
        row: dict[str, Any] = {"id": key, "name": name}
        rows.append(row)
        target = folder / f"{_safe(key)}-{_safe(name)}"
        if target.is_file() and target.stat().st_size == file.get("size"):
            row["path"] = str(target)
            continue
        url = str(file.get("url_private_download") or file.get("url_private") or "")
        if file.get("mode") == "external" or (url and not is_slack_url(url)):
            row["problem"] = "served outside Slack: the token is not sent there"
            continue
        if not url:
            row["problem"] = f"Slack gives no address for it (mode {file.get('mode')})"
            continue
        try:
            data = get(url, token, limit)
        except BridgeError as exc:
            row["problem"] = exc.message
            continue
        if _is_login_page(data, file):
            row["problem"] = "Slack answered its sign-in page: the token needs files:read"
            continue
        folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(f".{target.name}.part")
        partial.write_bytes(data)
        partial.replace(target)
        row["path"] = str(target)
    return rows


def _safe(name: str) -> str:
    return re.sub(r"[^\w.-]", "_", name)[-150:]
