"""Watch a review that was requested over Slack, whichever side of it you are on.

A review request arrives as a Slack message, the review is posted on the merge request, and
then nothing happens for hours or days. Polling it by hand is the part that gets dropped, and
the failure is silent: the author answers, nobody notices, the MR sits. This turns the wait
into a background process that prints a line ONLY when there is something to act on.

The four rules:

1. **There must be a Slack thread.** The request is the anchor, not the MR. No thread, no
   monitor: an MR nobody asked you about is not your queue.
2. **The MR (and a ticket key, if any) are resolved from that thread**, not passed by hand.
   ``--mr`` / ``--ticket`` exist only for a genuinely ambiguous thread.
3. **Once resolved, it stays quiet until somebody else does something**, and prints it at once.
   What is already pending at start is said once; then it holds.
4. **It exits on its own when the review is over:** merged or closed; and for a reviewer,
   approved by you, or you are no longer a reviewer (nor the assignee).

Which side you are on is read from the MR: its author is you, or not. A reviewer is told of
comments and new commits; the author, of comments and approvals given or taken back. Both are told
what anybody else writes in the Slack conversation, not only in the request's thread, because
people answer wherever they are. The monitor does not guess what a message is about: what is
surely yours says ``yours``, and what its reader has to judge says ``judge``.

Every terminal state prints, and a transient failure is counted and retried: only
``MAX_CONSECUTIVE_FAILURES`` in a row is reported, so silence never stands for an outage.

Every stdout line is an event; diagnostics go to stderr.
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import (
    ApiError,
    AuthenticationError,
    BridgeError,
    ConfigError,
    GuardError,
    NotFoundError,
    ValidationError,
)

from review_monitor.sources import Sources

MAX_CONSECUTIVE_FAILURES = 10
"""A poll that fails this many times in a row is an outage worth an event."""

PERMANENT = (AuthenticationError, NotFoundError, ValidationError, ConfigError, GuardError)
"""Failures that waiting does not heal: a 404, a rejected token, a missing scope. Retrying them
ten times only delays the answer by ten intervals, so the monitor stops at the first."""
SHAPE = (KeyError, TypeError, ValueError, AttributeError)
"""What an answer of the wrong shape raises while it is read: counted as a failed poll."""

MR_URL = re.compile(r"(https?)://([\w.:-]+)/([\w./-]+?)/-/merge_requests/(\d+)")
PATH_BANG = re.compile(r"(?<![\w./-])([\w.-]+(?:/[\w.-]+)+)[ \t]*!(\d{1,6})\b")
"""``group/repo !351``: a project path and a number on one line."""
BANG = re.compile(r"(?:([\w.-]+)[ \t]*!|(?<![\w/])!)(\d{1,6})\b")
"""``widget!351``, ``widget !351`` or a bare ``!351``. The lookbehind belongs to the bare form
only: on the first it would reject GitLab's own short reference."""
TICKET = re.compile(r"\b([A-Z][A-Z0-9]{1,9})-(\d+)\b")
STANDARDS = frozenset({"UTF", "SHA", "ISO", "RFC", "CVE", "TLS", "HTTP", "PEP"})
"""Prefixes that look like a ticket key and are a standard's name instead."""
PERMALINK = re.compile(r"/archives/([A-Z0-9]+)/p(\d{10})(\d{6})")

SNIPPET = 220
NOT_SAID = frozenset(
    {
        "channel_join",
        "channel_leave",
        "channel_name",
        "channel_purpose",
        "channel_topic",
        "group_join",
        "group_leave",
        "pinned_item",
        "tombstone",
    }
)
"""Messages Slack writes itself: nobody said them."""


# --------------------------------------------------------------------------- #
# Rule 1: the thread is the anchor                                             #
# --------------------------------------------------------------------------- #
def parse_permalink(url: str) -> tuple[str, str]:
    """``(channel, thread ts)`` from a Slack message permalink.

    A permalink to a reply carries ``?thread_ts=``: the thread it belongs to is the anchor,
    not the reply, because ``conversations.replies`` on a reply's ts returns that reply alone.

    Raises:
        ValidationError: the text holds no ``/archives/<channel>/p<16 digits>``.
    """
    match = PERMALINK.search(url)
    if not match:
        raise ValidationError(
            f"not a Slack message permalink: {url}",
            detail="expected https://<workspace>.slack.com/archives/<channel>/p<16 digits> "
            "(rule 1: the request thread is the anchor)",
        )
    channel, seconds, micros = match.groups()
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    thread = (query.get("thread_ts") or [""])[0]
    return channel, thread or f"{seconds}.{micros}"


# --------------------------------------------------------------------------- #
# Rule 2: the MR and the ticket key come out of the thread                     #
# --------------------------------------------------------------------------- #
def normal_host(netloc: str, scheme: str = "https") -> str:
    """``GitLab.Example.com:443`` and ``gitlab.example.com`` are one host."""
    host = netloc.strip().lower()
    default = {"https": ":443", "http": ":80"}.get(scheme.lower(), "")
    return host.removesuffix(default) if default else host


def _host(match: re.Match[str]) -> str:
    return normal_host(match.group(2), match.group(1))


def parse_mr_url(url: str, host: str) -> tuple[str, int]:
    """``(project path, iid)`` from an MR URL on ``host``.

    Raises:
        ValidationError: not an MR URL, or one on another host.
    """
    match = MR_URL.search(url)
    if not match:
        raise ValidationError(f"not a merge request URL: {url}")
    if _host(match) != normal_host(host):
        raise ValidationError(
            f"the MR is on {_host(match)}, and GITLAB_HOST is {host}",
            detail="set GITLAB_HOST to the host the review lives on",
        )
    return match.group(3), int(match.group(4))


def first_ticket(text: str) -> str | None:
    for match in TICKET.finditer(text):
        if match.group(1) not in STANDARDS:
            return match.group(0)
    return None


def resolve_targets(
    messages: list[dict[str, Any]], *, host: str, project: str | None = None
) -> tuple[str | None, int | None, str | None]:
    """The MR and a ticket key, read from the whole thread (rule 2).

    The whole thread, because the link routinely lands in a follow-up. Most specific first:

    1. an MR URL on ``host`` (one on another host is refused, not watched on the wrong one);
    2. ``group/repo !351``, path and number on one line;
    3. with ``project`` given, ``!351`` is that project's: after its repo name first, then
       after any other word. A path naming another project is never it.

    ``word !351`` without ``project`` resolves nothing: the word is as likely to be prose
    ("please review !351") as a repository.

    Raises:
        ValidationError: the thread links MRs, but none on ``host``.
    """
    blob = "\n".join(str(m.get("text") or "") for m in messages)
    ticket = first_ticket(MR_URL.sub(" ", blob))
    urls = list(MR_URL.finditer(blob))
    ours = [m for m in urls if _host(m) == normal_host(host)]
    if ours and (not project or any(m.group(3) == project for m in ours)):
        chosen = next((m for m in ours if not project or m.group(3) == project), ours[0])
        return chosen.group(3), int(chosen.group(4)), ticket
    if urls and not ours:
        others = sorted({_host(m) for m in urls})
        raise ValidationError(
            f"the thread links merge requests on {', '.join(others)}, and GITLAB_HOST is {host}",
            detail="set GITLAB_HOST to the host the review lives on, or pass --mr",
        )
    text = MR_URL.sub(" ", blob)
    paths = list(PATH_BANG.finditer(text))
    if not project:
        if paths:
            return paths[0].group(1), int(paths[0].group(2)), ticket
        return None, None, ticket
    project = project.strip("/")
    named = [m for m in paths if m.group(1) == project]
    if named:
        return project, int(named[0].group(2)), ticket
    repo = project.rsplit("/", 1)[-1]
    claimed = {m.start(2) for m in paths}  # bangs that belong to another project's path
    bangs = [m for m in BANG.finditer(text) if m.start(2) not in claimed]
    if not bangs:
        return None, None, ticket
    chosen = next((m for m in bangs if m.group(1) == repo), bangs[0])
    return project, int(chosen.group(2)), ticket


# --------------------------------------------------------------------------- #
# State                                                                        #
# --------------------------------------------------------------------------- #
def load_state(path: Path, anchor: str) -> dict[str, Any]:
    """What a previous run left in ``path`` about the review ``anchor``; ``{}`` when it is not
    there yet, or empty.

    The caller chose the file, so anything else in it is somebody's: it is refused rather than
    written over, and so is the state of another review, which would silence this one.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise ValidationError(f"--state {path}: cannot be read: {exc}") from exc
    if not text.strip():
        return {}
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        loaded = None
    if not isinstance(loaded, dict) or "note_ids" not in loaded:
        raise ValidationError(
            f"--state {path}: not a state file of this program; it was left as it is",
            detail="name a file that does not exist yet, or leave --state out",
        )
    if loaded.get("review", anchor) != anchor:
        raise ValidationError(
            f"--state {path}: it is the state of {loaded['review']}, not of {anchor}",
            detail="each review needs a file of its own",
        )
    return loaded


def save_state(path: Path, state: dict[str, Any]) -> None:
    """Resume state: seen note ids, seen Slack ts, last head sha.

    Written whole or not at all: a temporary file in the same directory, then
    ``os.replace``. A crash mid-write leaves the previous state, not a truncated file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(json.dumps(state, indent=2))
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


# --------------------------------------------------------------------------- #
# Rules 3 and 4: one poll                                                      #
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Watch:
    project: str
    iid: int
    ticket: str | None
    channel: str
    thread_ts: str
    me: str
    """GitLab username of this account."""
    slack_me: frozenset[str]
    """Slack ids that are us: the user id, and the bot's user and bot ids when known."""
    workspace: str = ""
    """``https://<workspace>.slack.com``, for links; ``""``: no links."""
    only_thread: bool = False
    """Leave out what is written in the conversation outside the request's thread."""

    @property
    def anchor(self) -> str:
        """Which review this is, as its state file says it."""
        return f"{self.project}!{self.iid}@{self.channel}-{self.thread_ts}"

    @property
    def label(self) -> str:
        return f"{self.ticket or 'review'} {self.project.split('/')[-1]}!{self.iid}"


YOURS = "yours"
"""Surely about this review."""
JUDGE = "judge"
"""Written near it: whoever reads the event decides whether it is about this review."""


@dataclass(frozen=True)
class Event:
    """One thing somebody else did."""

    kind: str
    """``gitlab_comment``, ``gitlab_commits``, ``gitlab_approved``, ``gitlab_unapproved`` or
    ``slack_message``."""
    said: str
    """The event in one line, for a person."""
    author: str = ""
    text: str = ""
    link: str = ""
    turn: str = YOURS
    more: dict[str, Any] = field(default_factory=dict)
    """What only this kind has: ``note_id``; or ``ts``, ``thread_ts`` and so on."""

    def __str__(self) -> str:
        return f"{self.said} ({self.link})" if self.turn == JUDGE and self.link else self.said

    def row(self) -> dict[str, Any]:
        found = {"event": self.kind, "turn": self.turn, "author": self.author, "text": self.text}
        return {**found, "link": self.link, **self.more}


@dataclass
class Poll:
    """What one pass found: a terminal reason, or the events that are yours."""

    terminal: str | None = None
    """``merged`` / ``closed`` / ``approved`` / ``unassigned``: the watch is over; ``error``:
    it stopped on a failure that waiting does not heal."""
    message: str = ""
    events: list[Event] = field(default_factory=list)
    url: str = ""
    state: dict[str, Any] = field(default_factory=dict)
    """The state after this poll. Committed by the caller once the events were said."""

    def lines(self, label: str) -> str:
        if self.terminal:
            return f"[{label}] {self.message}"
        sure = any(e.turn == YOURS for e in self.events)
        header = f"[{label}] {'your turn' if sure else 'is it yours?'} — {len(self.events)} new:"
        return "\n".join([header, *(f"  • {e}" for e in self.events), f"  {self.url}"])


def _author(message: dict[str, Any]) -> str:
    """Who posted it: a user id, else a bot's name or id. Never "None"."""
    if message.get("user"):
        return str(message["user"])
    name = message.get("username") or (message.get("bot_profile") or {}).get("name")
    if name:
        return str(name)
    return f"bot {message.get('bot_id') or 'unknown'}"


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())[:SNIPPET]


def role(watch: Watch, mr: dict[str, Any]) -> str:
    """``author`` when the MR is ours, else ``reviewer``."""
    return "author" if (mr.get("author") or {}).get("username") == watch.me else "reviewer"


def _link(watch: Watch, ts: str, thread: str) -> str:
    if not watch.workspace:
        return ""
    link = f"{watch.workspace}/archives/{watch.channel}/p{ts.replace('.', '')}"
    return link if thread == ts else f"{link}?thread_ts={thread}&cid={watch.channel}"


def _conversation(watch: Watch, sources: Sources, seen: set[str]) -> list[dict[str, Any]]:
    """The request's thread and, unless only it was asked for, what was written in the
    conversation since: its messages, and the replies of the threads with a new one."""
    found = {
        str(m["ts"]): {"thread_ts": watch.thread_ts, **m}
        for m in sources.thread(watch.channel, watch.thread_ts)
        if m.get("ts")
    }
    if watch.only_thread:
        return list(found.values())
    for message in sources.history(watch.channel, watch.thread_ts):
        ts = str(message.get("ts") or "")
        if not ts or message.get("subtype") in NOT_SAID:
            continue
        found.setdefault(ts, message)
        latest = str(message.get("latest_reply") or "")
        if latest and latest not in seen and ts != watch.thread_ts:
            for reply in sources.thread(watch.channel, ts):
                found.setdefault(str(reply.get("ts") or ts), reply)
    return sorted(found.values(), key=lambda m: float(m["ts"]))


def _slack_event(watch: Watch, message: dict[str, Any]) -> Event:
    ts = str(message["ts"])
    thread = str(message.get("thread_ts") or ts)
    ours = thread == watch.thread_ts
    who, text = _author(message), _flat(message.get("text"))
    where = "reply" if ours else "message outside the thread"
    return Event(
        "slack_message",
        f"Slack {where} from {who}: {text}",
        who,
        text,
        _link(watch, ts, thread),
        YOURS if ours else JUDGE,
        {
            "channel": watch.channel,
            "ts": ts,
            "thread_ts": thread,
            "in_request_thread": ours,
            "new_thread": thread == ts,
        },
    )


def poll_once(watch: Watch, state: dict[str, Any], sources: Sources) -> Poll:
    """One pass. Terminal states are checked first: never announce activity on a dead
    review.

    ``state`` is not touched: the next state comes back in :attr:`Poll.state`. A poll that
    fails halfway must not have marked anything seen, or the retry stays silent about it.
    """
    state = copy.deepcopy(state)
    mr = sources.merge_request(watch.project, watch.iid)

    # --- rule 4: terminal states ---
    if mr.get("state") in ("merged", "closed"):
        return Poll(terminal=mr["state"], message=f"MR is {mr['state']} — monitor done.")

    approvals = sources.approvals(watch.project, watch.iid)
    approvers = {a["user"]["username"] for a in approvals.get("approved_by", [])}
    mine = role(watch, mr) == "author"
    if watch.me in approvers and not mine:
        return Poll(terminal="approved", message=f"approved by {watch.me} — monitor done.")

    assigned = {r["username"] for r in mr.get("reviewers", [])}
    assigned |= {a["username"] for a in mr.get("assignees", [])}
    if watch.me in assigned:
        state["was_assigned"] = True
    elif state.get("was_assigned") and not mine:
        # "No longer": a review asked for in Slack without adding you in GitLab is watched
        # until your approval, a merge or a close; only losing a place you had ends it.
        now = ", ".join(sorted(assigned)) or "nobody"
        return Poll(
            terminal="unassigned",
            message=f"{watch.me} is no longer a reviewer (now: {now}) — monitor done.",
        )

    # --- rule 3: what did somebody else do? ---
    events: list[Event] = []
    url = str(mr.get("web_url", ""))

    head = mr["sha"]
    if state.get("sha") and state["sha"] != head and not mine:  # its author knows: they pushed
        said = (
            f"new commits: {state['sha'][:8]} -> {head[:8]} "
            f"({mr.get('changes_count')} files) — the branch moved under the review"
        )
        more = {"from_sha": state["sha"], "to_sha": head}
        events.append(Event("gitlab_commits", said, link=url, more=more))
    state["sha"] = head

    if mine:
        had, given = set(state.get("approved_by", [])), approvers - {watch.me}
        for who in sorted(given - had):
            events.append(Event("gitlab_approved", f"approved by @{who}", who, link=url))
        for who in sorted(had - given):
            events.append(Event("gitlab_unapproved", f"@{who}'s approval is gone", who, link=url))
        state["approved_by"] = sorted(given)

    notes = sources.notes(watch.project, watch.iid)
    seen = set(state.get("note_ids", []))
    for note in notes:
        # System notes fire on every push and every label change; counting them as "they
        # answered" is what makes a monitor like this cry wolf until it is muted.
        if note.get("system") or note["id"] in seen or note["author"]["username"] == watch.me:
            continue
        who, text = note["author"]["username"], _flat(note.get("body"))
        link = f"{url}#note_{note['id']}" if url else ""
        said = f"MR comment by @{who}: {text}"
        events.append(Event("gitlab_comment", said, who, text, link, more={"note_id": note["id"]}))
    state["note_ids"] = sorted(seen | {n["id"] for n in notes})

    seen_ts = set(state.get("slack_ts", []))
    messages = _conversation(watch, sources, seen_ts)
    for message in messages:
        ts = message.get("ts")
        if ts in seen_ts or {message.get("user"), message.get("bot_id")} & watch.slack_me:
            continue
        if ts == watch.thread_ts and not state.get("slack_ts"):
            continue  # the request itself, already handled
        events.append(_slack_event(watch, message))
    state["slack_ts"] = sorted(seen_ts | {m["ts"] for m in messages if m.get("ts")})

    state["role"] = "author" if mine else "reviewer"
    return Poll(events=events, url=url, state=state)


# --------------------------------------------------------------------------- #
# The loop                                                                     #
# --------------------------------------------------------------------------- #
Emit = Callable[[Poll | None, str], None]
"""``emit(poll, text)``: one stdout event. ``poll`` is ``None`` for the outage."""
Log = Callable[[str], None]


def plain_emit(poll: Poll | None, text: str) -> None:
    """The exact lines, unwrapped: a rich console off a tty wraps at 80 columns and would
    split one event into several, and the label's ``[...]`` reads as markup."""
    del poll
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def run(
    watch: Watch,
    sources: Sources,
    *,
    state_path: Path | None = None,
    interval: float,
    emit: Emit = plain_emit,
    log: Log | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, Poll | None]:
    """Poll until the review is over. Returns ``(exit code, last poll)``.

    What was already said is remembered in memory, and also in ``state_path`` when there is
    one, which a later run picks up. Nothing else is ever written.

    0: a terminal state (rule 4). 1: ``MAX_CONSECUTIVE_FAILURES`` polls in a row failed;
    that is emitted too, so silence never stands for an outage.

    Raises:
        AuthenticationError, NotFoundError, ValidationError, ConfigError, GuardError: at the
            first occurrence, after one event saying the monitor stops.
    """
    say: Log = log or (lambda message: print(message, file=sys.stderr, flush=True))
    state = load_state(state_path, watch.anchor) if state_path else {}
    first = True
    failures = 0

    while True:
        try:
            try:
                poll = poll_once(watch, state, sources)
            except SHAPE as shape:
                raise ApiError(
                    f"unexpected answer shape ({type(shape).__name__}: {shape})"
                ) from shape
        except PERMANENT as error:
            stopped = Poll(terminal="error", message=f"monitor stopping — {error.message}")
            emit(stopped, stopped.lines(watch.label))
            raise
        except (BridgeError, OSError) as error:
            failures += 1
            say(f"poll failed ({failures}/{MAX_CONSECUTIVE_FAILURES}): {error}")
            if failures >= MAX_CONSECUTIVE_FAILURES:
                emit(
                    None,
                    f"[{watch.label}] monitor stopping — {failures} consecutive "
                    f"poll failures: {error}",
                )
                return 1, None
        else:
            failures = 0
            if poll.terminal:
                emit(poll, poll.lines(watch.label))
                return 0, poll
            # Said first, then recorded: an event that could not be written to stdout (the
            # reader went away) must not be saved as seen.
            if poll.events:
                emit(poll, poll.lines(watch.label))
            state = poll.state
            if state_path:
                try:
                    save_state(state_path, {"review": watch.anchor, **state})
                except OSError as error:
                    say(f"state not saved ({error}); a restart may repeat these events")
            if first and not state.get("was_assigned") and state["role"] == "reviewer":
                say(
                    f"{watch.me} is neither reviewer nor assignee of {watch.label}: the watch "
                    "ends on your approval, a merge or a close"
                )
            if first:
                # Rule 3: whatever was already pending went out above, once; from here on
                # only a change speaks.
                say(f"{watch.label}: armed as {state['role']} at {state['sha'][:8]}, holding")
                first = False
        sleep(interval)
