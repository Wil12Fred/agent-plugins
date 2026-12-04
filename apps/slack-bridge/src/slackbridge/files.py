"""Files attached to a thread, saved where a session can open them.

A reply carrying a screenshot reached the session as its text alone, and "the exercises sit
below the example" meant nothing. Slack serves files only to a token with ``files:read``: the
bot lacks it, the operator's user token has it.
"""

from __future__ import annotations

import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from agent_sessions.ports import Attachment, Message

from slackbridge.config import SlackConfig

Download = Callable[[str, str, int], bytes]
NO_TOKEN = "falta SLACK_TOKEN con files:read"
EXTERNAL = "es un enlace externo a Slack"
LOGIN_PAGE = "Slack devolvió una página de login"


def _safe(name: str) -> str:
    return re.sub(r"[^\w.-]", "_", name)


@dataclass(frozen=True)
class SlackFile(Attachment):
    """An attachment that knows where Slack serves it."""

    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def of(cls, raw: dict[str, Any]) -> SlackFile:
        return cls(_safe(str(raw.get("name") or raw.get("id") or "archivo")), raw=raw)


def is_slack_url(url: str) -> bool:
    """True for an https URL on slack.com: the only place the token may be sent.

    ``url_private`` of an *external* file (a Drive or remote link) is whatever URL its author
    chose; sending the operator's token there gives it away.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (host == "slack.com" or host.endswith(".slack.com"))


class SlackOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """urllib repeats ``Authorization`` on a redirect to any host; here it may not leave Slack."""

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        if not is_slack_url(newurl):
            raise ValueError("redirección fuera de Slack")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str, token: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    opener = urllib.request.build_opener(SlackOnlyRedirects)
    with opener.open(request, timeout=30) as response:
        data: bytes = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"pesa más de {limit // 1_000_000} MB")
    return data


def fetched(message: Message, config: SlackConfig, get: Download = download) -> Message:
    """``message`` with each attachment on disk, or with why it is not: a file that cannot be
    fetched is still named, so the session knows something is missing."""
    folder = Path(config["attachments_dir"]) / _safe(f"{message.channel}-{message.thread}")
    return replace(
        message, attachments=tuple(_one(a, folder, config, get) for a in message.attachments)
    )


def _one(file: Attachment, folder: Path, config: SlackConfig, get: Download) -> Attachment:
    raw = file.raw if isinstance(file, SlackFile) else {}
    target = folder / f"{raw.get('id', 'F')}-{file.name}"
    if target.is_file():
        return replace(file, path=target)
    url = raw.get("url_private_download") or raw.get("url_private")
    if not url or not config.user_token:
        return replace(file, problem=NO_TOKEN)
    if raw.get("mode") == "external" or not is_slack_url(str(url)):
        return replace(file, problem=EXTERNAL)
    try:
        data = get(str(url), config.user_token, config["attachment_bytes"])
    except Exception as exc:  # noqa: BLE001 - reported to the session, not raised
        return replace(file, problem=str(exc))
    if data[:15].lower().startswith(b"<!doctype html") or data[:5] == b"<html":
        return replace(file, problem=LOGIN_PAGE)
    folder.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return replace(file, path=target)
