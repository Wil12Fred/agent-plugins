"""Where the GitLab host and the token come from. Neither has a default.

A client that guessed a host would answer "project not found" for a project that exists on
another one, which reads exactly like a real answer. So ``GITLAB_HOST`` and ``GITLAB_TOKEN``
are required by default. The operator can name a different token variable with
``GITLAB_TOKEN_ENV`` or choose a keyring entry.

The token is sent as the ``PRIVATE-TOKEN`` header and is never printed; every error message
has it removed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from opscore.errors import ConfigError
from opscore.secrets import resolve

HOST_ENV = "GITLAB_HOST"
TOKEN_ENV = "GITLAB_TOKEN"
TOKEN_SOURCE_ENV = "GITLAB_TOKEN_ENV"
KEYRING_ENV = ("GITLAB_KEYRING_SERVICE", "GITLAB_KEYRING_ACCOUNT")
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True)
class GitLabConfig:
    base_url: str
    """Scheme and host, e.g. ``https://gitlab.example.com``; the API is under ``/api/v4``."""
    token: str

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).netloc

    def __repr__(self) -> str:  # a dataclass repr would print the token
        return f"GitLabConfig(base_url={self.base_url!r}, token=<hidden>)"


def base_url() -> str:
    """``GITLAB_HOST`` as ``https://host``.

    Raises:
        ConfigError: unset, or not a bare host (a path, a user, plain http to another machine).
    """
    raw = os.environ.get(HOST_ENV, "").strip().rstrip("/")
    if not raw:
        raise ConfigError(
            f"no GitLab host: set {HOST_ENV}",
            detail="the host only, e.g. gitlab.example.com (https:// is assumed); no default",
        )
    full = raw if "://" in raw else f"https://{raw}"
    parts = urlsplit(full)
    bare = not (parts.path or parts.query or parts.fragment or parts.username or parts.password)
    if parts.scheme not in {"https", "http"} or not parts.hostname or not bare:
        raise ConfigError(
            f"{HOST_ENV} is not a host: {raw!r}",
            detail="expected gitlab.example.com or https://gitlab.example.com, with no path",
        )
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise ConfigError(
            f"{HOST_ENV} uses http:// for another machine",
            detail="the token would cross the network in clear; use https://",
        )
    return f"{parts.scheme}://{parts.netloc.lower()}"


def token() -> str:
    """The configured token variable, or the explicitly configured keyring entry."""
    variable = os.environ.get(TOKEN_SOURCE_ENV, "").strip() or TOKEN_ENV
    service, account = (os.environ.get(name, "").strip() for name in KEYRING_ENV)
    keyring = (service, account) if service and account else None
    found = resolve(env_var=variable, keyring=keyring, required=False)
    if not found:
        if variable != TOKEN_ENV:
            raise ConfigError(
                f"no GitLab token in the variable named by {TOKEN_SOURCE_ENV}",
                detail="set that variable in .env or the environment",
            )
        raise ConfigError(
            f"no GitLab token: set {TOKEN_ENV}",
            detail="a personal access token (read_api to read, api to write), or name a "
            f"keyring entry with {KEYRING_ENV[0]} and {KEYRING_ENV[1]}",
        )
    return found.strip()


def load() -> GitLabConfig:
    """Both values, the host first: a token is never read before where it goes is known."""
    return GitLabConfig(base_url=base_url(), token=token())
