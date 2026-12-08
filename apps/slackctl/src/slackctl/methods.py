"""The Slack Web API's methods, from Slack's published OpenAPI document.

Every Slack method has one shape: ``POST https://slack.com/api/<method>`` with its arguments
form-encoded. So any method can be called by name, described or not; the document only adds
the help, the argument names and which are required.

Slack stopped updating that document, so it lacks the newest methods. They still work: a name
with a dot that the document does not know is sent as it is, with a warning.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path
from typing import Any

from opscore import apigateway as gw
from opscore.errors import NotFoundError, ValidationError

SOURCE = gw.Source(
    "web-api",
    "https://raw.githubusercontent.com/slackapi/slack-api-specs/master/web-api/"
    "slack_web_openapi_v2.json",
    "the Slack Web API",
    max_age_days=90,
)
DOCS = "https://api.slack.com/methods/"
READ_VERBS = (
    *gw.READ_VERBS,
    "history",
    "replies",
    "info",
    "test",
    "members",
    "export",
    "access",
)
"""The last part of a method that only reads: ``conversations.history``, ``users.info``."""
NAME = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+$")
"""A method name: segments of letters, digits and underscores, joined by dots. Anything else
(``chat.postMessage#.list``, ``chat.postMessage?x=.list``) would reach another method while
its last part looked like a read."""
NOT_READS = frozenset(
    {
        "files.getuploadurlexternal",
        "oauth.access",
        "oauth.token",
        "oauth.v2.access",
        "oauth.v2.exchange",
        "openid.connect.token",
    }
)
"""Named like reads, and they are not: one reserves an upload, the others mint tokens."""
MINTS = frozenset({"access", "exchange", "token"})
"""A last part that hands out a credential, whatever the family: a write."""


def valid_name(name: str) -> str:
    """``name`` when it is a method name and nothing more; raises otherwise."""
    if not NAME.fullmatch(name):
        raise ValidationError(
            f"{name!r} is not a Slack method name",
            detail="a method is family.name in letters, digits and underscores, "
            "e.g. conversations.history",
        )
    return name


@dataclass(frozen=True)
class Arg:
    name: str
    required: bool
    kind: str
    description: str


@dataclass(frozen=True)
class Method:
    name: str
    """``chat.postMessage``."""
    summary: str = ""
    args: tuple[Arg, ...] = ()
    known: bool = True
    """Whether the published document describes it."""
    closest: tuple[str, ...] = ()
    """For an unknown name: the described ones it is closest to."""

    @property
    def command(self) -> str:
        return gw.kebab(self.name)

    @property
    def reads(self) -> bool:
        last = self.name.rsplit(".", 1)[-1]
        if self.name.lower() in NOT_READS or last.lower() in MINTS:
            return False
        return gw.kebab(last).split("-")[0] in READ_VERBS

    def view(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": self.command,
            "reads": self.reads,
            "known": self.known,
            "summary": self.summary,
            "docs": DOCS + self.name,
            "args": [
                {
                    "name": a.name,
                    "type": a.kind,
                    "required": a.required,
                    "description": a.description,
                }
                for a in self.args
            ],
        }


def methods(document: Mapping[str, Any]) -> dict[str, Method]:
    """Every method the document describes, by name. ``token`` is never an argument."""
    found: dict[str, Method] = {}
    for path, item in (document.get("paths") or {}).items():
        name = str(path).strip("/")
        for raw in (item or {}).values():
            if not isinstance(raw, Mapping):
                continue
            args = tuple(
                Arg(
                    str(p.get("name")),
                    bool(p.get("required")),
                    str(p.get("type") or "string"),
                    " ".join(str(p.get("description") or "").split())[:300],
                )
                for p in raw.get("parameters") or ()
                if isinstance(p, Mapping)
                and p.get("in") in {"query", "formData"}
                and p.get("name") != "token"
            )
            summary = " ".join(str(raw.get("description") or "").split())
            found[name] = Method(name, summary, args)
    return found


@dataclass(frozen=True)
class Table:
    by_name: Mapping[str, Method]

    def get(self, name: str) -> Method:
        """By ``chat.postMessage`` or ``chat-post-message``; an unknown dotted name passes."""
        if name in self.by_name:
            return self.by_name[name]
        for method in self.by_name.values():
            if method.command == name:
                return method
        if "." in name:
            valid_name(name)
            near = get_close_matches(name, list(self.by_name), n=3, cutoff=0.8)
            return Method(name, known=False, closest=tuple(near))
        near = get_close_matches(
            gw.kebab(name), [m.command for m in self.by_name.values()], n=5, cutoff=0.6
        )
        raise NotFoundError(
            f"no Slack method {name!r}",
            detail=("closest: " + ", ".join(near))
            if near
            else "a method is family.name, e.g. chat.postMessage",
        )

    def search(self, text: str = "") -> list[Method]:
        words = [w for w in gw.kebab(text).split("-") if w]
        return [
            m
            for m in self.by_name.values()
            if all(w in f"{m.command} {m.name.lower()} {m.summary.lower()}" for w in words)
        ]


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "slackctl" / "openapi"


def table(*, refresh: bool = False) -> Table:
    return Table(methods(gw.document(SOURCE, cache_dir(), refresh=refresh)))
