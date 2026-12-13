"""What people do with Slack every week, in one command each: a thread from its link, a person or
a channel by name, a direct message, an emptied channel."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

from opscore.errors import ApiError, GuardError, NotFoundError, ValidationError

from slackctl.client import Slack, every_page

USER_ID = re.compile(r"[UW][A-Z0-9]{6,}")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
PERMALINK = re.compile(r"/archives/([A-Z0-9]+)/p(\d{10})(\d{6})/?")


@dataclass(frozen=True)
class Place:
    """A message: its channel, its time and, for a reply, its thread's first message."""

    channel: str
    ts: str
    thread: str = ""


def place(link: str) -> Place:
    """The message a Slack permalink points at."""
    parts = urlsplit(link.strip().strip("<>").split("|")[0])
    found = PERMALINK.fullmatch(parts.path)
    host = (parts.hostname or "").lower()
    if found is None or not host.endswith(".slack.com"):
        raise ValidationError(
            f"{link!r} is not a link to a Slack message",
            detail="copy it with 'Copy link': https://….slack.com/archives/C…/p…",
        )
    channel, seconds, micros = found.groups()
    thread = parse_qs(parts.query).get("thread_ts", [""])[0]
    return Place(channel, f"{seconds}.{micros}", thread)


# --- a thread -----------------------------------------------------------------
def thread(slack: Slack, where: Place) -> list[dict[str, Any]]:
    """The whole thread ``where`` is in, oldest first, whichever of its messages it names."""

    def read(ts: str) -> list[dict[str, Any]]:
        answer = every_page(
            slack, "conversations.replies", {"channel": where.channel, "ts": ts, "limit": "200"}
        )
        if answer.get("truncated"):
            raise ApiError(
                "the thread is longer than 100 pages: read it with conversations.replies"
            )
        return [m for m in answer.get("messages") or [] if isinstance(m, dict)]

    found = read(where.thread or where.ts)
    first = str(found[0].get("thread_ts") or "") if found else ""
    if first and first != found[0].get("ts"):
        found = read(first)  # a reply's link without its thread
    return found


def shown(message: Mapping[str, Any], names: Mapping[str, str]) -> dict[str, Any]:
    """The parts of a message a reader needs."""
    author = str(message.get("user") or message.get("bot_id") or "")
    row: dict[str, Any] = {"ts": message.get("ts"), "user": author}
    if name := names.get(author) or message.get("username"):
        row["name"] = name
    row["text"] = message.get("text") or ""
    if files := message.get("files"):
        row["files"] = [{k: f.get(k) for k in ("id", "name", "size")} for f in files]
    return row


def names(slack: Slack, messages: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Each author's name by id. One that cannot be read stays an id."""
    found: dict[str, str] = {}
    for user in dict.fromkeys(str(m["user"]) for m in messages if m.get("user")):
        try:
            found[user] = person(slack.call("users.info", {"user": user}, reads=True)["user"])[
                "name"
            ]
        except ApiError:
            continue
    return found


def files_at(slack: Slack, where: Place, *, whole_thread: bool) -> list[dict[str, Any]]:
    """The files of one message, or of its whole thread."""
    messages = thread(slack, where)
    if not whole_thread:
        messages = [m for m in messages if m.get("ts") == where.ts]
    return [f for m in messages for f in m.get("files") or [] if isinstance(f, dict)]


# --- people and channels ------------------------------------------------------
def fold(text: object) -> str:
    """For comparing names: no accents, no case."""
    plain = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in plain if not unicodedata.combining(c)).casefold().strip()


def person(user: Mapping[str, Any]) -> dict[str, Any]:
    profile = user.get("profile") or {}
    return {
        "id": user.get("id"),
        "name": profile.get("real_name") or user.get("real_name") or user.get("name"),
        "display_name": profile.get("display_name") or "",
        "handle": user.get("name"),
        "email": profile.get("email"),
        "bot": bool(user.get("is_bot")),
        "deleted": bool(user.get("deleted")),
    }


def find_user(slack: Slack, text: str, *, deleted: bool = False) -> dict[str, Any]:
    """The people ``text`` may be: an id, an email, or words of a name. Exact names first."""
    if not text.strip():
        raise ValidationError("say who: an id, an email or a name")
    if USER_ID.fullmatch(text) or EMAIL.fullmatch(text):
        method, key = (
            ("users.info", "user") if "@" not in text else ("users.lookupByEmail", "email")
        )
        try:
            row = person(slack.call(method, {key: text}, reads=True)["user"])
        except ApiError as exc:
            if exc.message.endswith(("users_not_found", "user_not_found")):
                return {"count": 0, "users": []}
            raise
        return {"count": 1, "users": [row]}
    answer = every_page(slack, "users.list", {"limit": "500"})
    words = fold(text).split()
    rows = []
    for user in answer.get("members") or []:
        row = person(user)
        known = [fold(row[k]) for k in ("name", "display_name", "handle", "email")]
        if (deleted or not row["deleted"]) and all(w in " ".join(known) for w in words):
            rows.append((fold(text) not in known, str(row["name"]), row))
    rows.sort(key=lambda r: r[:2])
    found: dict[str, Any] = {"count": len(rows), "users": [r[2] for r in rows]}
    return _cut(found, answer)


def find_channel(slack: Slack, text: str, *, archived: bool = False) -> dict[str, Any]:
    """The channels whose name holds every word of ``text``; the exact name first."""
    words = fold(text.lstrip("#")).split()
    if not words:
        raise ValidationError("say which channel: part of its name")
    answer = every_page(
        slack,
        "conversations.list",
        {
            "types": "public_channel,private_channel",
            "exclude_archived": "false" if archived else "true",
            "limit": "999",
        },
    )
    rows = [
        {
            "id": c.get("id"),
            "name": c.get("name"),
            "private": bool(c.get("is_private")),
            "member": bool(c.get("is_member")),
            "archived": bool(c.get("is_archived")),
        }
        for c in answer.get("channels") or []
        if all(w in fold(c.get("name")) for w in words)
    ]
    rows.sort(key=lambda r: (fold(r["name"]) != " ".join(words), str(r["name"])))
    return _cut({"count": len(rows), "channels": rows}, answer)


def _cut(found: dict[str, Any], answer: Mapping[str, Any]) -> dict[str, Any]:
    """A search over a listing that was cut may have missed somebody: say so."""
    return {**found, "truncated": True} if answer.get("truncated") else found


def recipient(slack: Slack, text: str) -> dict[str, Any]:
    """The one person ``text`` names. Several, or none, is an error: a message goes to one."""
    found = find_user(slack, text)
    rows = found["users"]
    exact = [
        r for r in rows if fold(text) in {fold(r[k]) for k in ("name", "display_name", "handle")}
    ]
    if len(rows) != 1 and len(exact) == 1 and not found.get("truncated"):
        rows = exact
    if not rows:
        raise NotFoundError(f"nobody matches {text!r}", detail="try an email or an id")
    if len(rows) > 1:
        listed = ", ".join(f"{r['name']} ({r['id']})" for r in rows[:10])
        raise ValidationError(f"{text!r} is {len(rows)} people", detail=f"use an id: {listed}")
    return dict(rows[0])


def send_dm(slack: Slack, user: str, text: str) -> dict[str, Any]:
    opened = slack.call("conversations.open", {"users": user}, reads=False)
    channel = str(opened["channel"]["id"])
    sent = slack.call("chat.postMessage", {"channel": channel, "text": text}, reads=False)
    return {"channel": channel, "ts": sent.get("ts")}


# --- emptying a channel -------------------------------------------------------
@dataclass(frozen=True)
class Author:
    """One token and who it is. Only what it wrote is ever deleted with it."""

    slack: Slack
    ids: frozenset[str]

    @classmethod
    def of(cls, slack: Slack) -> Author:
        me = slack.call("auth.test", {}, reads=True)
        return cls(slack, frozenset(str(me[k]) for k in ("user_id", "bot_id") if me.get(k)))

    def wrote(self, message: Mapping[str, Any]) -> bool:
        return bool(self.ids & {str(message.get("user")), str(message.get("bot_id"))})


def written(reader: Slack, channel: str, authors: Iterable[Author]) -> dict[str, Any]:
    """What ``authors`` wrote in ``channel``: each ``(ts, author)``, replies before the message
    they hang from, since a deleted parent hides them. ``others`` counts what stays."""
    who = list(authors)
    mine: list[tuple[str, Author]] = []
    others = 0
    top = every_page(reader, "conversations.history", {"channel": channel, "limit": "200"})
    for message in top.get("messages") or []:
        branch = [message]
        if message.get("reply_count"):
            branch = [*thread(reader, Place(channel, str(message["ts"])))[1:], message]
        for one in branch:
            owner = next((a for a in who if a.wrote(one)), None)
            if owner is None:
                others += 1
            else:
                mine.append((str(one["ts"]), owner))
    return _cut({"mine": mine, "others": others}, top)


def purge(channel: str, found: Mapping[str, Any], expect: int | None) -> dict[str, Any]:
    """Delete what :func:`written` found, if it is still the number the rehearsal gave."""
    mine: list[tuple[str, Author]] = found["mine"]
    if expect != len(mine):
        raise GuardError(
            f"refusing to delete {len(mine)} messages of {channel}",
            detail=f"look first with --dry-run, then pass --expect {len(mine)}",
        )
    failed: dict[str, str] = {}
    for ts, author in mine:
        try:
            author.slack.call("chat.delete", {"channel": channel, "ts": ts}, reads=False)
        except ApiError as exc:
            if not exc.message.endswith("message_not_found"):
                failed[ts] = exc.message
    return {"deleted": len(mine) - len(failed), "failed": failed, "left": found["others"]}
