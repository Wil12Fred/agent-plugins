"""Where the facts come from: GitLab's REST API (v4) and a Slack thread, both read-only.

GitLab's host and token come from the environment, with **no default host**: a monitor that
guessed a host would report "MR not found" for a review that exists, which reads exactly like a
real answer. ``GITLAB_HOST`` and ``GITLAB_TOKEN`` are the names ``glab`` reads too, so one
configuration serves both.

Slack goes through ``slackctl``'s client and token rules (``SLACK_TOKEN``, or the keyring entry
named by ``SLACK_KEYRING_SERVICE`` / ``SLACK_KEYRING_ACCOUNT``). Neither side has a method here
that writes.
"""

from __future__ import annotations

import os
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from opscore.errors import ApiError, AuthenticationError, ConfigError, ValidationError
from opscore.rest import Call, Rest
from opscore.secrets import resolve
from slackctl import client, config

HOST_ENV = "GITLAB_HOST"
TOKEN_ENV = "GITLAB_TOKEN"
PER_PAGE = 100
MAX_PAGES = 50


class Sources(Protocol):
    """What one poll reads. Faked in tests."""

    def merge_request(self, project: str, iid: int) -> dict[str, Any]: ...
    def approvals(self, project: str, iid: int) -> dict[str, Any]: ...
    def notes(self, project: str, iid: int) -> list[dict[str, Any]]: ...
    def thread(self, channel: str, ts: str) -> list[dict[str, Any]]: ...
    def history(self, channel: str, since: str) -> list[dict[str, Any]]: ...


# --- GitLab -------------------------------------------------------------------
@dataclass(frozen=True)
class GitLabConfig:
    base_url: str
    """Scheme and host, e.g. ``https://gitlab.example.com``."""
    token: str

    @property
    def host(self) -> str:
        """Lower case, without the scheme's default port."""
        parts = urllib.parse.urlsplit(self.base_url)
        host = parts.netloc.lower()
        default = {"https": ":443", "http": ":80"}[parts.scheme]
        return host.removesuffix(default)


def gitlab_config() -> GitLabConfig:
    """Resolve the GitLab host and token, naming what is missing rather than guessing.

    Raises:
        ConfigError: ``GITLAB_HOST`` or ``GITLAB_TOKEN`` is unset, or the host has a path.
    """
    raw = os.environ.get(HOST_ENV, "").strip().rstrip("/")
    if not raw:
        raise ConfigError(
            f"no GitLab host: set {HOST_ENV}",
            detail="the host only, e.g. gitlab.example.com (https:// is assumed); no default",
        )
    base = raw if "://" in raw else f"https://{raw}"
    parts = urllib.parse.urlsplit(base)
    if parts.scheme not in ("https", "http") or not parts.netloc or parts.path:
        raise ConfigError(
            f"{HOST_ENV} is not a host: {raw!r}",
            detail="expected gitlab.example.com or https://gitlab.example.com, with no path",
        )
    token = resolve(env_var=TOKEN_ENV, required=False)
    if not token:
        raise ConfigError(
            f"no GitLab token: set {TOKEN_ENV}",
            detail="a personal access token with read_api scope",
        )
    found = GitLabConfig(base_url=f"{parts.scheme}://{parts.netloc}", token=token)
    return GitLabConfig(base_url=f"{parts.scheme}://{found.host}", token=token)


def mr_path(project: str, iid: int) -> str:
    return f"/projects/{urllib.parse.quote(project, safe='')}/merge_requests/{iid}"


class GitLab:
    """The four GitLab reads the monitor needs. GET only."""

    def __init__(self, settings: GitLabConfig, rest: Rest | None = None) -> None:
        self.rest = rest or Rest(
            base_url=f"{settings.base_url}/api/v4",
            headers={"PRIVATE-TOKEN": settings.token},
            secrets=(settings.token,),
        )

    def _get(self, path: str, what: str, params: dict[str, str] | None = None) -> Any:
        return self.rest.perform(Call("GET", path, what, params=params or {}))

    def _object(self, path: str, what: str) -> dict[str, Any]:
        found = self._get(path, what)
        if not isinstance(found, dict):
            raise ApiError(f"could not {what}: the answer is not an object")
        return found

    def me(self) -> str:
        return str(self._object("/user", "read the token's user")["username"])

    def merge_request(self, project: str, iid: int) -> dict[str, Any]:
        return self._object(mr_path(project, iid), f"read {project}!{iid}")

    def approvals(self, project: str, iid: int) -> dict[str, Any]:
        return self._object(f"{mr_path(project, iid)}/approvals", f"read approvals of !{iid}")

    def notes(self, project: str, iid: int) -> list[dict[str, Any]]:
        """Every note, oldest first, following pages until a short one."""
        found: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            batch = self._get(
                f"{mr_path(project, iid)}/notes",
                f"read notes of !{iid}",
                {
                    "sort": "asc",
                    "order_by": "created_at",
                    "per_page": str(PER_PAGE),
                    "page": str(page),
                },
            )
            if not isinstance(batch, list):
                raise ApiError(f"could not read notes of !{iid}: the answer is not a list")
            found.extend(batch)
            if len(batch) < PER_PAGE:
                break
        return found


# --- Slack --------------------------------------------------------------------
class SlackThread:
    """A thread and who we are, through slackctl's client. Reads only."""

    def __init__(self, slack: client.Slack | None = None) -> None:
        self.slack = slack or client.Slack(token=config.token("user"))

    def identities(self) -> set[str]:
        """Who this token posts as: its user id, and its bot id for a bot token."""
        found = self.slack.call("auth.test", {}, reads=True)
        return {str(found[k]) for k in ("user_id", "bot_id") if found.get(k)}

    def thread(self, channel: str, ts: str) -> list[dict[str, Any]]:
        answer = client.every_page(
            self.slack, "conversations.replies", {"channel": channel, "ts": ts, "limit": "200"}
        )
        messages = answer.get("messages") or []
        return [m for m in messages if isinstance(m, dict)]

    def history(self, channel: str, since: str) -> list[dict[str, Any]]:
        """The conversation's own messages from ``since`` on; replies in threads are not here.

        Raises:
            ValidationError: there are more than can be read. Half of them would be silence
                about the rest.
        """
        wanted = {"channel": channel, "oldest": since, "inclusive": "true", "limit": "200"}
        answer = client.every_page(self.slack, "conversations.history", wanted)
        if answer.get("truncated"):
            raise ValidationError(
                "too many messages in the conversation since the request",
                detail="watch the request's thread only: --only-thread",
            )
        return [m for m in answer.get("messages") or [] if isinstance(m, dict)]


def our_identities(user: SlackThread, warn: Callable[[str], None]) -> set[str]:
    """The Slack ids that are us: the user's, and the app's when ``SLACK_BOT_TOKEN`` is set.

    The bot token is optional, only to recognise posts made as the app. One that is stale or
    revoked is warned about once and left out, rather than stopping the monitor.
    """
    found = user.identities()
    if not os.environ.get("SLACK_BOT_TOKEN", "").strip():
        return found
    try:
        bot = SlackThread(client.Slack(token=config.token("bot")))
        return found | bot.identities()
    except AuthenticationError as error:
        warn(
            f"SLACK_BOT_TOKEN was not accepted ({error.message}); "
            "posts made as the app will count as replies by someone else"
        )
        return found


class Live:
    """GitLab and Slack together, as :class:`Sources`."""

    def __init__(self, gitlab: GitLab, slack: SlackThread) -> None:
        self.gitlab = gitlab
        self.slack = slack

    def merge_request(self, project: str, iid: int) -> dict[str, Any]:
        return self.gitlab.merge_request(project, iid)

    def approvals(self, project: str, iid: int) -> dict[str, Any]:
        return self.gitlab.approvals(project, iid)

    def notes(self, project: str, iid: int) -> list[dict[str, Any]]:
        return self.gitlab.notes(project, iid)

    def thread(self, channel: str, ts: str) -> list[dict[str, Any]]:
        return self.slack.thread(channel, ts)

    def history(self, channel: str, since: str) -> list[dict[str, Any]]:
        return self.slack.history(channel, since)
