"""What a phone on the home network may ask of the session manager, behind a token of its own.

It forwards and keeps no conversation. A chat that only talks is a keyed session of the
application channel, which listens on loopback only; like any other it is a session of its
program, and what was said in it is read from there.

It also shows every session on this machine (Claude Code, Codex) through the session manager's
own command: the list, the archived ones, what was said in one; archives, brings back, compacts
or deletes one; and sends one a message, which runs in the background while the app reads the
history for the answer. What a session is doing is streamed while the app has it open.

Files attached to a message are kept here (``chat_files``); the skills a session can call, and the
account's connectors a project loads, are read from the programs that own them.
"""

from __future__ import annotations

import argparse
import contextlib
import hmac
import json
import os
import queue
import re
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import chat_files

from sessions_api import speech

KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
"""A chat key: what may go into the channel's URL."""
CHAT = re.compile(r"^/v1/chats/([^/]+)$")
MESSAGES = re.compile(r"^/v1/chats/([^/]+)/messages$")
MAX_BODY = 1_000_000
LIMITS_TIMEOUT = 40
"""Seconds ``plan-limits`` may take: it asks Claude Code, about 3.5 s, which it lets take 30."""
"""The most a request body may be: a long history fits; a mistake does not."""
SID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]{3,63}$")
"""A machine session's id or a unique prefix of it; never an option."""
SESSIONS = re.compile(r"^/v1/sessions$")
HISTORY = re.compile(r"^/v1/sessions/([^/]+)/history$")
SESSION = re.compile(r"^/v1/sessions/([^/]+)$")
ACTION = re.compile(r"^/v1/sessions/([^/]+)/(archive|unarchive|compact|stop|close|open)$")
ACTIONS = {
    "archive": ["sessions", "archive", "{sid}", "--confirm-prod-write"],
    "unarchive": ["sessions", "unarchive", "{sid}", "--confirm-prod-write"],
    "stop": ["sessions", "stop", "{sid}", "--confirm-prod-write"],
    "close": ["sessions", "close", "{sid}", "--confirm-prod-write"],
    # In a terminal on this machine, its engine's own; where it went is said.
    "open": ["sessions", "open", "{sid}", "--confirm-prod-write"],
    # The session manager's control word: Claude's own `/compact`, in the session.
    "compact": ["sessions", "send", "{sid}", "compact", "--wait", "5", "--confirm-prod-write"],
    "delete": ["sessions", "delete", "{sid}", "--confirm-prod-write"],
}
"""What each action runs; each answers in words, a refusal included."""
DONE = {"archive": "archived", "delete": "deleted", "stop": "stopped"}
"""What says that it was done, for the ones that can be refused."""
FILE = re.compile(r"^/v1/files/([0-9a-f]{16})$")
CONNECTORS_TIMEOUT = 90
"""Seconds the connectors may take to list: each one is asked whether it answers."""
START = re.compile(r"^/v1/starts/([0-9a-f]{16})$")
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,63}$")
EFFORT = re.compile(r"^[a-z]{1,12}$")
ANSWER = re.compile(r"^/v1/sessions/([^/]+)/answer$")
PERMISSION = re.compile(r"^/v1/sessions/([^/]+)/permission$")
"""What an open session asks permission for, allowed this once or refused."""
CALL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$")
"""The id of a call a session made (``needs.permission.id``): never read as an option."""
ANSWER_TIMEOUT = 90
"""Seconds an answer may take: it is typed into the session, some two for each question, and read
back."""
MOST_QUESTIONS = 20
MOST_WORDS = 1000
"""The longest answer in one's own words, as the session manager has it."""
MODE = re.compile(r"^/v1/sessions/([^/]+)/mode$")
MODES = ("manual", "acceptEdits", "plan", "auto")
"""The permission modes a session can be put in from here. Not those that ask nobody: a session is
only started in them, by its configuration."""
SWITCH = re.compile(r"^/v1/sessions/([^/]+)/model$")
RENAME = re.compile(r"^/v1/sessions/([^/]+)/name$")
MAX_NAME = 100
"""The longest name, as the session manager has it."""
REPLY = re.compile(r"^/v1/sessions/([^/]+)/messages$")
WATCH = re.compile(r"^/v1/sessions/([^/]+)/activity$")
EVENTS = "/v1/sessions/events"
"""Every session as it changes, to whoever listens: one session manager for all of them."""
EVENTS_KEPT = 500
"""Events kept for one that comes back (``Last-Event-ID``); further back, it reads the list."""
EVENTS_AGAIN = 1.0
"""Seconds before the session manager is started again, when it ends while somebody listens."""
CHATS_KEPT = 30.0
"""Seconds the channel's chats are reused for the rows of events: they change when one is made."""
INSIDE = re.compile(r"^/v1/sessions/([^/]+)/inside(?:/([0-9A-Za-z-]{4,64}))?$")
SPOKEN = re.compile(r"^/v1/speech/([0-9a-f]{32})$")
"""What runs inside a session, or one of those things."""
WATCH_SECONDS = 1800
"""Seconds one watch lasts; the app asks again."""
PING_SECONDS = 10
"""Silence between pings: how soon a phone that went away is noticed."""
SEND_TIMEOUT = 960
"""Seconds a message to a session may take: a resumed Claude turn is given 900."""
SEND_WAIT = 30
"""Seconds the session manager waits for a live session's answer before it lets go."""
MAX_TEXT = 20_000
"""The most a message may be."""
LIST_LIMIT = 1000
"""Sessions per engine: all of them, in practice (264 here, about 100 KB)."""
COMPACT_TIMEOUT = 300
"""Seconds a compaction may take: the model rewrites the whole conversation."""
SESSIONS_TIMEOUT = 60
"""Seconds the session manager may take to read its transcripts; it takes about 3."""
HISTORY_LIMIT = 200
"""The most messages one read returns: the newest."""
CONTEXT = re.compile(r"\s*Context \(JSON, from the application\):[\s\S]*$")
"""What an application sent along for the model: it is not what the person said."""
AGENTS = ("claude:", "codex:")
"""The models whose own program remembers a conversation."""
REMEMBERED = 40
"""The messages a model that remembers nothing is given back, at most."""
LISTED = (
    "app",
    "engine",
    "sid",
    "short",
    "name",
    "status",
    "title",
    "project",
    "running",
    "model",
    "effort",
    "context_tokens",
    "context_window",
    "updated_at",
    "parent",
    "doing",
    "worker",
    "can",
    "needs",
)
"""What a listed session shows; its process id stays on the machine."""
CHATS_TIMEOUT = 3
"""Seconds the channel may take to say which chats it has: the list does not wait for it."""
CHANNEL_TIMEOUT = 600
"""Seconds the channel may stay silent; it pings every 10 s while a model works."""


def _answers(payload: Any) -> dict[str, Any] | None:
    """A form's answer, only what it is made of; ``None`` when it is not one."""
    if not isinstance(payload, dict):
        return None
    form, given = payload.get("id"), payload.get("answers")
    if not isinstance(form, str) or not 0 < len(form) <= 200:
        return None
    if not isinstance(given, list) or not 0 < len(given) <= MOST_QUESTIONS:
        return None
    answers = []
    for one in given:
        choices, text = (
            (one.get("choices"), one.get("text", "")) if isinstance(one, dict) else (0, 0)
        )
        if not isinstance(choices, list) or not isinstance(text, str) or len(text) > MOST_WORDS:
            return None
        if not all(type(place) is int and 0 <= place < 100 for place in choices):
            return None
        if not choices and not text.strip():
            return None
        answers.append({"choices": choices, "text": text})
    return {"id": form, "answers": answers}


def _unfit(model: object, effort: object) -> str:
    """Why these are no model and effort to put on a command line; ``""``: they are."""
    if not isinstance(model, str) or (model and not MODEL.match(model)):
        return "a model is letters, digits and . _ : [ ] -"
    if not isinstance(effort, str) or (effort and not EFFORT.match(effort)):
        return "an effort is one word: low, medium, high"
    return ""


def bare(sid: str) -> str:
    """An id without its prefix and dashes: the channel and the programs write one differently."""
    return sid.replace("-", "")[-32:]


def whole(sid: str) -> str:
    """An id as the programs write it: a channel's ``conv_<32 hex>`` is a UUID without dashes."""
    last = sid.rpartition("_")[2]
    if "_" not in sid or not re.fullmatch(r"[0-9a-f]{32}", last):
        return sid
    return "-".join((last[:8], last[8:12], last[12:16], last[16:20], last[20:]))


def spoken(messages: list[Any]) -> list[dict[str, Any]]:
    """What was said, without what only the programs needed: the context an application sent, and
    the object an answer came in when its worker asks for ``{"reply"}``."""
    found = []
    for one in messages:
        if not isinstance(one, dict):
            continue
        content = str(one.get("content") or "")
        if one.get("role") == "user":
            content = CONTEXT.sub("", content)
        elif content.lstrip().startswith("{"):
            with contextlib.suppress(ValueError):
                answer = json.loads(content)
                if isinstance(answer, dict) and isinstance(answer.get("reply"), str):
                    content = answer["reply"]
        found.append({**one, "content": content})
    return found


def pairs(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Whole exchanges only, as the channel takes them: a question with no answer is left out."""
    found: list[dict[str, str]] = []
    for asked, answered in zip(messages, messages[1:], strict=False):
        both = (asked, answered)
        whose = [m["role"] for m in both] == ["user", "assistant"]
        if whose and all(m["content"].strip() for m in both):
            found += [{"role": m["role"], "content": m["content"]} for m in both]
    return found


class Unconfigured(Exception):
    """A required variable is unset: its name is the message."""


@dataclass(frozen=True)
class Settings:
    token: str
    channel_url: str
    channel_key: str
    profile: str
    sessions_command: tuple[str, ...] = ("agent-sessions",)
    files_folder: Path = Path("~/.local/state/sessions-api/files")
    transcribe_command: tuple[str, ...] = ()
    """Run with a recording's path; prints what is said in it. Empty: none is transcribed."""
    connectors_command: tuple[str, ...] = ()
    """The ``session_loads.py`` of the agents' toolkit. Empty: no connectors are shown."""
    client: str = ""
    """Who it asks for: the session manager then shows only the projects it gave that name."""
    speech_command: tuple[str, ...] = ()
    """A voice: ``--lang``, ``--out`` a WAV, the words on its input. Empty: none reads aloud."""
    limits_command: tuple[str, ...] = ()
    """``plan-limits``: how much of each plan limit is used. Empty: none is shown."""

    @property
    def sessions(self) -> tuple[str, ...]:
        return ("sessions", "--as", self.client) if self.client else ("sessions",)

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Settings:
        def need(name: str) -> str:
            value = environ.get(name, "").strip()
            if not value:
                raise Unconfigured(name)
            return value

        return cls(
            token=need("SESSIONS_API_TOKEN"),
            channel_url=need("SESSIONS_API_CHANNEL_URL").rstrip("/"),
            channel_key=need("SESSIONS_API_CHANNEL_KEY"),
            profile=environ.get("SESSIONS_API_PROFILE", "").strip() or "chat",
            sessions_command=tuple(shlex.split(environ.get("SESSIONS_API_SESSIONS_COMMAND", "")))
            or ("agent-sessions",),
            client=environ.get("SESSIONS_API_CLIENT", "").strip(),
            files_folder=Path(
                environ.get("SESSIONS_API_FILES", "").strip() or cls.files_folder
            ).expanduser(),
            transcribe_command=tuple(
                shlex.split(environ.get("SESSIONS_API_TRANSCRIBE_COMMAND", ""))
            ),
            connectors_command=tuple(
                shlex.split(environ.get("SESSIONS_API_CONNECTORS_COMMAND", ""))
            ),
            speech_command=tuple(shlex.split(environ.get("SESSIONS_API_SPEECH_COMMAND", ""))),
            limits_command=tuple(shlex.split(environ.get("SESSIONS_API_LIMITS_COMMAND", ""))),
        )


class Sends:
    """What was sent to each machine session, while it runs and after: in memory only."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.by_sid: dict[str, dict[str, Any]] = {}

    def start(self, sid: str) -> bool:
        with self.lock:
            if self.by_sid.get(sid, {}).get("state") == "sending":
                return False
            self.by_sid[sid] = {"state": "sending", "result": "", "started": time.time()}
            return True

    def finish(self, sid: str, state: str, result: str, session: str = "") -> None:
        with self.lock:
            self.by_sid[sid] = {
                **self.by_sid.get(sid, {}),
                "state": state,
                "result": result,
                **({"sid": session} if session else {}),
            }

    def of(self, sid: str) -> dict[str, Any]:
        with self.lock:
            found = dict(self.by_sid.get(sid) or {"state": "none", "result": ""})
        if "started" in found:
            found["seconds"] = round(time.time() - found.pop("started"))
        return found


def chats_of(settings: Settings) -> list[dict[str, str]]:
    """The channel's chats that have a conversation (``key``, ``session_id``, ``model``).

    None when it does not answer: their sessions are listed all the same, and can be read."""
    request = urllib.request.Request(
        f"{settings.channel_url}/v1/apps/{settings.profile}/sessions",
        headers={"Authorization": f"Bearer {settings.channel_key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=CHATS_TIMEOUT) as answer:
            found = json.load(answer).get("sessions") or []
    except (OSError, ValueError):
        return []
    return [
        {k: str(one.get(k) or "") for k in ("key", "session_id", "model")}
        for one in found
        if isinstance(one, dict) and one.get("session_id")
    ]


def listed(one: Mapping[str, Any], chats: Mapping[str, dict[str, str]]) -> dict[str, Any]:
    """A row of the session manager as the app is given it: what it shows, and its chat."""
    return {
        **{k: one.get(k) for k in LISTED},
        "open": bool(one.get("pid")),
        "title": CONTEXT.sub("", str(one.get("title") or "")),
        "chat": chats.get(bare(str(one.get("sid") or ""))),
    }


class Hub:
    """One ``sessions events`` for every listener: started with the first, stopped with the last,
    started again (and ``resync`` said) when it ends while somebody listens. Each event gets an
    id; the last ones are kept for a listener that comes back."""

    def __init__(
        self, command: list[str], shape: Any, words: tuple[str, ...] = ("sessions",)
    ) -> None:
        self.command, self.shape, self.words = command, shape, words
        self.lock = threading.Lock()
        self.listeners: set[queue.Queue[tuple[int, dict[str, Any]]]] = set()
        self.child: subprocess.Popen[str] | None = None
        self.kept: list[tuple[int, dict[str, Any]]] = []
        self.last = 0

    def join(self) -> queue.Queue[tuple[int, dict[str, Any]]]:
        mine: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()
        with self.lock:
            self.listeners.add(mine)
            if self.child is None:
                self._start()
        return mine

    def leave(self, mine: queue.Queue[tuple[int, dict[str, Any]]]) -> None:
        with self.lock:
            self.listeners.discard(mine)
            if not self.listeners and self.child is not None:
                child, self.child = self.child, None
                _end(child)

    def since(self, last: int) -> list[tuple[int, dict[str, Any]]] | None:
        """What came after ``last``; ``None`` when that is no longer kept."""
        with self.lock:
            if last > self.last or (self.kept and last < self.kept[0][0] - 1):
                return None
            return [one for one in self.kept if one[0] > last]

    def _start(self) -> None:
        child = subprocess.Popen(
            [*self.command, "--json", *self.words, "events"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        )
        self.child = child
        threading.Thread(target=self._read, args=(child,), daemon=True).start()

    def _read(self, child: subprocess.Popen[str]) -> None:
        assert child.stdout is not None
        for line in child.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("change"):
                self.publish(event)
        child.wait()
        child.stdout.close()
        time.sleep(EVENTS_AGAIN)
        with self.lock:
            if self.child is child and self.listeners:
                self._start()  # it says resync first: whatever happened meanwhile is read again

    def publish(self, event: dict[str, Any]) -> None:
        if isinstance(event.get("row"), dict):
            event = {**event, "row": self.shape(event["row"])}
        with self.lock:
            self.last += 1
            self.kept = [*self.kept[-(EVENTS_KEPT - 1) :], (self.last, event)]
            for one in self.listeners:
                one.put((self.last, event))


def _end(child: subprocess.Popen[str]) -> None:
    # Its own group: the command may be a wrapper, whose child would stay behind.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGKILL)


class Handler(BaseHTTPRequestHandler):
    settings: Settings
    hub: Hub
    sends: Sends
    starts: Sends
    files: chat_files.Files
    voice: speech.Voice
    connecting: threading.Lock
    """One at a time: a listing opens the project's own settings for a moment."""
    server_version = "sessions-api/0.1"

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        path = self.path.split("?", 1)[0]
        if method == "GET" and path == "/health":
            return self._json(200, {"ok": True})
        if not self._allowed():
            return self._error(401, "unauthorized", "send Authorization: Bearer <token>")
        base = f"/v1/apps/{self.settings.profile}"
        if method == "GET" and path == "/v1/models":
            return self._forward("GET", f"{base}/models", None)
        if method == "GET" and path == "/v1/chats":
            return self._forward("GET", f"{base}/sessions", None)
        if method == "GET" and path == EVENTS:
            return self._events()
        if method == "GET" and SESSIONS.match(path):
            return self._sessions(archived="archived=1" in self.path.partition("?")[2].split("&"))
        if method == "GET" and path == "/v1/folders":
            return self._folders()
        if method == "POST" and path == "/v1/hear":
            return self._hear()
        if method == "POST" and path == "/v1/files":
            return self._upload()
        if method == "DELETE" and (found := FILE.match(path)):
            self.files.drop(found.group(1))
            return self._json(200, {"id": found.group(1)})
        if method == "GET" and path == "/v1/limits":
            return self._limits()
        if method == "POST" and path == "/v1/speech":
            return self._speech()
        if method == "GET" and (found := SPOKEN.match(path)):
            return self._spoken(found.group(1))
        if method == "GET" and path == "/v1/skills":
            return self._skills()
        if method == "GET" and path == "/v1/session-models":
            return self._session_models()
        if path == "/v1/connectors" and method in ("GET", "PUT"):
            return self._connectors(change=method == "PUT")
        if method == "POST" and path == "/v1/sessions":
            return self._start()
        if method == "GET" and (found := START.match(path)):
            return self._json(200, self.starts.of(found.group(1)))
        if method == "POST" and (found := REPLY.match(path)):
            return self._send(found.group(1))
        if method == "GET" and (found := REPLY.match(path)):
            return self._json(200, self.sends.of(found.group(1)))
        if method == "POST" and (found := ACTION.match(path)):
            return self._act(found.group(2), found.group(1))
        if method == "POST" and (found := ANSWER.match(path)):
            return self._answer(found.group(1))
        if method == "POST" and (found := PERMISSION.match(path)):
            return self._permission(found.group(1))
        if method == "POST" and (found := MODE.match(path)):
            return self._mode(found.group(1))
        if method == "PUT" and (found := SWITCH.match(path)):
            return self._switch(found.group(1))
        if method == "PUT" and (found := RENAME.match(path)):
            return self._rename(found.group(1))
        if method == "DELETE" and (found := SESSION.match(path)):
            return self._act("delete", found.group(1))
        if method == "GET" and (found := HISTORY.match(path)):
            return self._history(found.group(1))
        if method == "GET" and (found := WATCH.match(path)):
            return self._watch(found.group(1))
        if method == "GET" and (found := INSIDE.match(path)):
            return self._inside(found.group(1), found.group(2) or "")
        if method == "POST" and (found := MESSAGES.match(path)):
            key = self._key(found.group(1))
            body = self._body()
            if key and body is not None:
                body = self._with_files(body)
            if key and body is not None:
                body = self._remembered(key, body)
                self._forward("POST", f"{base}/sessions/{key}/messages", body)
            return None
        if method == "DELETE" and (found := CHAT.match(path)):
            key = self._key(found.group(1))
            if key:
                self._forward("DELETE", f"{base}/sessions/{key}", None)
            return None
        return self._error(404, "not_found", f"no route {method} {path}")

    def _sessions(self, archived: bool) -> None:
        data = self._run(
            ["sessions", "list", "--limit", str(LIST_LIMIT), *(["--archived"] if archived else [])]
        )
        if data is not None:
            chats = {
                bare(one["session_id"]): {"key": one["key"], "model": one["model"]}
                for one in self._chats()
            }
            rows = [listed(one, chats) for one in data if isinstance(one, dict)]
            self._json(200, {"sessions": rows})

    def _events(self) -> None:
        """Every session as it changes, as Server-Sent Events: ``event: session`` with
        ``{change, sid, engine, row}`` (``row`` as the list gives it; ``null``: no longer listed),
        each with its ``id``. ``change: resync`` first and whenever some may have been missed: read
        the list again then. ``Last-Event-ID`` gives what came after it, when it is still kept."""
        mine = self.hub.join()
        self.close_connection = True
        try:
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            asked = self.headers.get("Last-Event-ID", "")
            if asked.isdigit():
                missed = self.hub.since(int(asked))
                for number, event in missed if missed is not None else []:
                    self._event(number, event)
                if missed is None:
                    self._event(0, {"change": "resync"})
            while True:
                try:
                    number, event = mine.get(timeout=PING_SECONDS)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self._event(number, event)
        except (OSError, ValueError):
            pass  # the app went away
        finally:
            self.hub.leave(mine)
        return None

    def _event(self, number: int, event: dict[str, Any]) -> None:
        head = f"id: {number}\n" if number else ""
        self.wfile.write(f"{head}event: session\ndata: {json.dumps(event)}\n\n".encode())
        self.wfile.flush()

    def _chats(self) -> list[dict[str, str]]:
        return chats_of(self.settings)

    def _remembered(self, key: str, raw: bytes) -> bytes:
        """The message with what was said before in its chat, for a model that remembers nothing.
        The programs of the others do, and a caller that sends ``history`` knows better."""
        asked = json.loads(raw)
        if "history" in asked or str(asked.get("model") or "").startswith(AGENTS):
            return raw
        sid = next((one["session_id"] for one in self._chats() if one["key"] == key), "")
        if not sid:
            return raw
        data = self._ask(["sessions", "history", whole(sid), "--limit", str(REMEMBERED)])[0]
        said = pairs(spoken(data.get("messages") or [])) if isinstance(data, dict) else []
        return json.dumps({**asked, "history": said}).encode() if said else raw

    def _query(self, name: str) -> str:
        return (urllib.parse.parse_qs(self.path.partition("?")[2]).get(name) or [""])[0]

    def _limits(self) -> None:
        """``{limits: [{sensor, engine, window, percent, resets_at, at, state}], now}``, from
        ``plan-limits --json list``: ``now`` is the server's clock, which ``at`` and ``resets_at``
        are of. ``501 not_set`` when no command is set."""
        if not self.settings.limits_command:
            return self._error(
                501, "not_set", "set SESSIONS_API_LIMITS_COMMAND on the server to see the limits"
            )
        try:
            done = subprocess.run(
                [*self.settings.limits_command, "--json", "list"],
                capture_output=True,
                text=True,
                timeout=LIMITS_TIMEOUT,
                stdin=subprocess.DEVNULL,
                check=False,
            )
            data = json.loads(done.stdout).get("data") if done.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
            data = None
        if not isinstance(data, list):
            return self._error(502, "limits_failed", "the plan's limits could not be read")
        return self._json(200, {"limits": data, "now": time.time()})

    def _speech(self) -> None:
        """``{text, lang?}``: the parts it is read in, ``{parts: [{id, text, lang}]}``, each heard
        from ``GET /v1/speech/<id>``. ``501 no_voice`` when none is set."""
        raw = self._body()
        if raw is None:
            return None
        body = json.loads(raw or b"{}")
        text = body.get("text") if isinstance(body, dict) else None
        lang = body.get("lang") if isinstance(body, dict) else ""
        if not isinstance(text, str) or not text.strip() or lang not in ("", None, "en", "es"):
            return self._error(400, "invalid_request", "send {text, lang?}: lang is en or es")
        try:
            found = self.voice.split(text, lang or "")
        except speech.Unspoken as why:
            return self._error(501, "no_voice", str(why))
        return self._json(
            200, {"parts": [{"id": one.id, "text": one.text, "lang": one.lang} for one in found]}
        )

    def _spoken(self, part: str) -> None:
        """A part's sound, as WAV: made now, one at a time, unless it is kept."""
        try:
            kept = self.voice.sound(part)
        except speech.Unspoken as why:
            return self._error(502, "voice_failed", str(why))
        if kept is None:
            return self._error(404, "not_found", "no such part: ask POST /v1/speech for it again")
        return self._raw(200, "audio/wav", kept.read_bytes())

    def _upload(self) -> None:
        """Keep a file sent as the raw body, ``?name=`` its own; the answer's ``id`` goes with a
        message."""
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if not 0 < size <= chat_files.MAX_FILE:
            self.close_connection = True  # the body is not read
            return self._error(
                413 if size else 400,
                "bad_file",
                f"send the file as the body: 1 byte to {chat_files.MAX_FILE // 10**6} MB",
            )
        try:
            kept = self.files.keep(
                self.rfile, size, self._query("name"), self.headers.get("Content-Type", "")
            )
        except chat_files.Refused as why:
            return self._error(400, "bad_file", str(why))
        except OSError as why:
            self.close_connection = True
            return self._error(
                507, "not_kept", f"the server could not keep the file: {why.strerror or why}"
            )
        return self._json(201, kept.shown())

    def _hear(self) -> None:
        """The words of a spoken turn sent as the raw body: ``{text}``, ``""`` when none were
        heard. The recording is not kept. ``501 no_ear`` when no transcriber is set."""
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if not 0 < size <= chat_files.MOST_HEARD:
            self.close_connection = True  # the body is not read
            return self._error(
                413 if size else 400,
                "bad_sound",
                f"send the recording as the body: 1 byte to {chat_files.MOST_HEARD // 10**6} MB",
            )
        try:
            text = self.files.hear(self.rfile, size, self.headers.get("Content-Type", ""))
        except chat_files.Refused as why:
            self.close_connection = True
            return self._error(400, "bad_sound", str(why))
        except chat_files.Unheard as why:
            code = (501, "no_ear") if not self.files.transcriber else (502, "not_heard")
            return self._error(*code, str(why))
        except OSError as why:
            return self._error(507, "not_heard", f"the server could not take it: {why}")
        return self._json(200, {"text": text})

    def _attached(self, asked: dict[str, Any]) -> list[chat_files.Kept] | None:
        """The files a message names, or None once an error was sent."""
        keys = asked.get("files") or []
        if (
            not isinstance(keys, list)
            or len(keys) > chat_files.MAX_FILES
            or not all(isinstance(k, str) for k in keys)
        ):
            self._error(
                400, "invalid_request", f"files: at most {chat_files.MAX_FILES} ids of /v1/files"
            )
            return None
        try:
            return self.files.of(keys)
        except chat_files.Refused as why:
            self._error(400, "bad_file", str(why))
            return None

    def _with_files(self, raw: bytes) -> bytes | None:
        """A chat's message with what was attached put in its text, as the channel takes it."""
        asked = json.loads(raw or b"{}")
        if not isinstance(asked, dict) or "files" not in asked:
            return raw
        kept = self._attached(asked)
        if kept is None:
            return None
        if chat_files.needs_sight(kept) and not str(asked.get("model") or "").startswith(
            ("claude:", "codex:")
        ):
            self._error(
                400, "no_sight", "this model does not see pictures: choose a Claude or Codex one"
            )
            return None
        try:
            text = chat_files.for_chat(str(asked.get("text") or "").strip(), kept)
        except chat_files.Refused as why:
            self._error(400, "bad_file", str(why))
            return None
        return json.dumps(
            {**{k: v for k, v in asked.items() if k != "files"}, "text": text}
        ).encode()

    def _place(self) -> tuple[str, str] | None:
        """``?engine=`` and ``?cwd=``: a folder that engine was told to trust, or None once an
        error was sent."""
        engine, cwd = self._query("engine"), self._query("cwd")
        folders = self._trusted()
        if folders is None:
            return None
        if not any(f["path"] == cwd and engine in f["engines"] for f in folders):
            self._error(
                403, "not_trusted", f"{engine or 'no engine'} was not told to trust {cwd!r}"
            )
            return None
        return engine, cwd

    def _session_models(self) -> None:
        """What a session of ``?engine=`` in ``?cwd=`` can run on, and what it gets by default."""
        engine, cwd = self._query("engine"), self._query("cwd")
        if not re.fullmatch(r"[a-z]{1,20}", engine) or not cwd.startswith("/"):
            return self._error(400, "invalid_request", "send ?engine= and ?cwd=")
        data = self._run(["sessions", "models", "--engine", engine, "--cwd", cwd])
        if data is not None:
            self._json(
                200,
                {
                    "default": data.get("default") or "",
                    "default_effort": data.get("default_effort") or "",
                    "models": data.get("models") or [],
                },
            )
        return None

    def _skills(self) -> None:
        """What a session of ``?engine=`` in ``?cwd=`` can be asked for by name."""
        engine, cwd = self._query("engine"), self._query("cwd")
        if not re.fullmatch(r"[a-z]{1,20}", engine) or not cwd.startswith("/"):
            return self._error(400, "invalid_request", "send ?engine= and ?cwd=")
        data = self._run(["sessions", "skills", "--engine", engine, "--cwd", cwd])
        if data is not None:
            self._json(
                200,
                {
                    "skills": [
                        {k: s.get(k) or "" for k in ("name", "description", "call")} for s in data
                    ]
                },
            )
        return None

    def _connectors(self, change: bool) -> None:
        """The account's connectors and whether sessions in ``?cwd=`` load them. ``PUT {"url",
        "on"}`` switches one for that project, in Claude Code; open sessions do not change."""
        raw = self._body() if change else b"{}"
        if raw is None:
            return None
        if not self.settings.connectors_command:
            return self._error(
                501,
                "not_set",
                "set SESSIONS_API_CONNECTORS_COMMAND on the server to see the connectors",
            )
        place = self._place()
        if place is None:
            return None
        engine, cwd = place
        command = [*self.settings.connectors_command, "--project", cwd, "--json"]
        if change:
            asked = json.loads(raw or b"{}")
            url, on = (
                (asked.get("url"), asked.get("on")) if isinstance(asked, dict) else (None, None)
            )
            if (
                engine != "claude"
                or not isinstance(url, str)
                or not isinstance(on, bool)
                or not re.fullmatch(r"https://[^\s*]+", url)
            ):
                return self._error(
                    400, "invalid_request", "send {url, on}; only Claude Code's are switched here"
                )
            command.append(f"--{'on' if on else 'off'}={url}")
        with self.connecting:
            try:
                done = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=CONNECTORS_TIMEOUT,
                    stdin=subprocess.DEVNULL,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                return self._error(502, "connectors_failed", "the connectors did not answer")
        try:
            data = json.loads(done.stdout)
        except ValueError:
            data = None
        why = (done.stderr.strip().splitlines() or ["the connectors did not answer"])[-1]
        if not isinstance(data, dict) or (change and done.returncode):
            return self._error(409 if change else 502, "connectors_failed", why)
        if change:
            return self._json(200, {"url": url, "on": on})
        rows = data.get(engine)
        if rows is None:
            return self._error(502, "connectors_failed", why)
        return self._json(
            200,
            {
                "connectors": [
                    {
                        "name": r.get("name"),
                        "url": r.get("url") or "",
                        "on": bool(r.get("on")),
                        "status": r.get("status") or "",
                        "switchable": engine == "claude",
                    }
                    for r in rows
                ]
            },
        )

    def _trusted(self) -> list[dict[str, Any]] | None:
        """The folders Claude Code or Codex was told to trust, or None once an error was sent."""
        data = self._run(["sessions", "folders"])
        if data is None:
            return None
        return [{"path": one["path"], "engines": str(one["engines"]).split(", ")} for one in data]

    def _folders(self) -> None:
        folders = self._trusted()
        if folders is not None:
            self._json(200, {"folders": folders})

    def _start(self) -> None:
        """Start a session in a trusted folder; ``202`` with an id, ``GET /v1/starts/<id>`` for
        how it goes. Claude Code opens in a terminal at once; Codex answers first, which may
        take minutes. A folder nobody trusted is refused: this door must not widen that list."""
        raw = self._body()
        if raw is None:
            return None
        payload = json.loads(raw or b"{}")
        asked = payload if isinstance(payload, dict) else {}
        engine, cwd, text, model, effort = (
            asked.get(k, "") for k in ("engine", "cwd", "text", "model", "effort")
        )
        if (
            not all(isinstance(v, str) for v in (engine, cwd, text, model, effort))
            or not ((text.strip() or asked.get("files")) and len(text) <= MAX_TEXT)
            or (model and not MODEL.match(model))
            or (effort and not EFFORT.match(effort))
        ):
            return self._error(
                400, "invalid_request", "send {engine, cwd, text, model?, effort?, files?}"
            )
        kept = self._attached(asked)
        if kept is None:
            return None
        folders = self._trusted()
        if folders is None:
            return None
        if not any(f["path"] == cwd and engine in f["engines"] for f in folders):
            return self._error(
                403, "not_trusted", f"{engine or 'no engine'} was not told to trust {cwd!r}"
            )
        command = [
            *self.settings.sessions_command,
            "--json",
            *self.settings.sessions,
            "new",
            "--plain",
            "--engine",
            engine,
            "--cwd",
            cwd,
            "--terminal",
            "tmux",
            *(["--model", model] if model else []),
            *(["--effort", effort] if effort else []),
            "--confirm-prod-write",
            "--",
            chat_files.for_session(text.strip(), kept),
        ]
        key = secrets.token_hex(8)
        self.starts.start(key)
        threading.Thread(
            target=self._deliver, args=(key, command, self.starts), daemon=True
        ).start()
        return self._json(202, {"id": key, "state": "sending"})

    def _history(self, sid: str) -> None:
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        data = self._run(["sessions", "history", sid, "--limit", str(HISTORY_LIMIT)])
        if data is not None:
            self._json(200, {**data, "messages": spoken(data.get("messages") or [])})
        return None

    def _inside(self, sid: str, key: str) -> None:
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        data = self._run(["sessions", "inside", sid, *([key] if key else [])])
        if data is not None:
            self._json(200, data if key else {"inside": data})
        return None

    def _watch(self, sid: str) -> None:
        """Stream what a session is doing: an ``activity`` event at each change, pings between.
        The watcher is stopped as soon as the app goes away."""
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        command = [
            *self.settings.sessions_command,
            "--json",
            *self.settings.sessions,
            "watch",
            sid,
            "--for",
            str(WATCH_SECONDS),
        ]
        try:
            watcher = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                start_new_session=True,
            )
        except FileNotFoundError:
            return self._error(
                502,
                "sessions_unavailable",
                f"{command[0]!r} is not installed here; set SESSIONS_API_SESSIONS_COMMAND",
            )
        lines: queue.Queue[str | None] = queue.Queue()

        def read() -> None:
            assert watcher.stdout is not None
            for line in watcher.stdout:
                lines.put(line)
            lines.put(None)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        self.close_connection = True
        try:
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                try:
                    line = lines.get(timeout=PING_SECONDS)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if line is None:
                    break
                said = json.loads(line)
                # A refusal comes as the session manager's usual envelope.
                event = "activity" if "steps" in said else "error"
                data = (
                    said
                    if event == "activity"
                    else {
                        "code": "sessions_failed",
                        "message": str(said.get("message") or "no answer"),
                    }
                )
                self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
                self.wfile.flush()
        except (OSError, ValueError):
            pass  # the app went away, or the watcher broke off
        finally:
            # Its own group: the command may be a wrapper, whose child would stay behind.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(watcher.pid, signal.SIGKILL)
            watcher.wait()
            reader.join(timeout=5)
            if watcher.stdout is not None:
                watcher.stdout.close()
        return None

    def _send(self, sid: str) -> None:
        """Start a message to a machine session; ``202`` at once, ``GET`` the same path for how
        it went. A live session has it typed into its terminal; a closed one is resumed."""
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        raw = self._body()
        if raw is None:
            return None
        payload = json.loads(raw or b"{}")
        asked = payload if isinstance(payload, dict) else {}
        text, model, effort = asked.get("text"), asked.get("model") or "", asked.get("effort") or ""
        if (
            not isinstance(text, str)
            or not (text.strip() or asked.get("files"))
            or len(text) > MAX_TEXT
        ):
            return self._error(
                400, "invalid_request", f'send {{"text"}}: 1 to {MAX_TEXT} characters'
            )
        if why := _unfit(model, effort):
            return self._error(400, "invalid_request", why)
        kept = self._attached(asked)
        if kept is None:
            return None
        if not self.sends.start(sid):
            return self._error(409, "busy", "a message to this session is still on its way")
        # `--` ends the options: a message that starts with a dash is still the message.
        # `--plain`: the person reads the answer here, so no directive about a channel.
        command = [
            *self.settings.sessions_command,
            "--json",
            *self.settings.sessions,
            "send",
            "--plain",
            "--wait",
            str(SEND_WAIT),
            *(["--model", model] if model else []),
            *(["--effort", effort] if effort else []),
            "--confirm-prod-write",
            sid,
            "--",
            chat_files.for_session(text.strip(), kept),
        ]
        threading.Thread(target=self._deliver, args=(sid, command), daemon=True).start()
        self._json(202, {"state": "sending"})
        return None

    def _deliver(self, sid: str, command: list[str], kept: Sends | None = None) -> None:
        kept = kept or self.sends
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, timeout=SEND_TIMEOUT, check=False
            )
        except FileNotFoundError:
            return kept.finish(sid, "failed", f"{command[0]!r} is not installed here")
        except subprocess.TimeoutExpired:
            return kept.finish(sid, "failed", f"no answer within {SEND_TIMEOUT}s")
        try:
            envelope = json.loads(done.stdout)
        except ValueError:
            envelope = {}
        if done.returncode == 0 and envelope.get("ok"):
            data = envelope.get("data") or {}
            said = data.get("response") or data.get("result") or ""
            return kept.finish(sid, "done", str(said), str(data.get("sid") or ""))
        why = envelope.get("message") or (done.stderr.strip().splitlines() or ["no answer"])[-1]
        return kept.finish(sid, "failed", str(why))

    def _switch(self, sid: str) -> None:
        """Give an open session another model or effort, as if typed into it: ``{open, result}``;
        ``409`` with why when it did not take them. Of a closed one nothing is changed: ``open``
        is false, and they go with its next message."""
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        raw = self._body()
        if raw is None:
            return None
        payload = json.loads(raw or b"{}")
        asked = payload if isinstance(payload, dict) else {}
        model, effort = asked.get("model") or "", asked.get("effort") or ""
        why = _unfit(model, effort) or ("" if model or effort else "send {model?, effort?}")
        if why:
            return self._error(400, "invalid_request", why)
        data = self._run(
            [
                "sessions",
                "switch",
                *(["--model", model] if model else []),
                *(["--effort", effort] if effort else []),
                "--confirm-prod-write",
                sid,
            ]
        )
        if data is None:
            return None
        if data.get("open") and not data.get("switched"):
            return self._error(409, "not_switched", str(data.get("result") or "it was not changed"))
        return self._json(200, {"open": bool(data.get("open")), "result": data.get("result") or ""})

    def _answer(self, sid: str) -> None:
        """Answer the form a session has open: ``{result}``. ``409 refused`` with why when it was
        not taken, and ``409 half_answered`` when it was typed and did not finish: that one is
        completed in its terminal, not sent again."""
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        raw = self._body()
        if raw is None:
            return None
        asked = _answers(json.loads(raw or b"{}"))
        if asked is None:
            return self._error(
                400,
                "invalid_request",
                'send {"id", "answers": [{"choices": [places], "text"}]}, one for each question,'
                f" the text at most {MOST_WORDS} characters",
            )
        data = self._run(
            ["sessions", "answer", sid, "--confirm-prod-write"],
            ANSWER_TIMEOUT,
            given=json.dumps(asked),
        )
        if data is None:
            return None
        said = str(data.get("result") or "")
        if data.get("half"):
            return self._error(409, "half_answered", said or "finish it in its terminal")
        if data.get("answered") is not True:
            return self._error(409, "refused", said or "it was not answered")
        return self._json(200, {"sid": sid, "result": said})

    def _permission(self, sid: str) -> None:
        """Allow, this once, or refuse what an open session asks permission for:
        ``{allowed, result}``. ``409 refused`` with why when the answer did not go in, the prompt
        having gone or changed among others."""
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        raw = self._body()
        if raw is None:
            return None
        payload = json.loads(raw or b"{}")
        asked = payload if isinstance(payload, dict) else {}
        call, allow = asked.get("id"), asked.get("allow")
        if not isinstance(call, str) or not CALL.match(call) or not isinstance(allow, bool):
            return self._error(
                400, "invalid_request", 'send {"id": needs.permission.id, "allow": true|false}'
            )
        flag = "--allow" if allow else "--deny"
        data = self._run(
            ["sessions", "approve", sid, "--id", call, flag, "--confirm-prod-write"],
            ANSWER_TIMEOUT,
        )
        if data is None:
            return None
        said = str(data.get("result") or "")
        if data.get("done") is not True:
            return self._error(409, "refused", said or "it was not answered")
        return self._json(200, {"sid": sid, "allowed": allow, "result": said})

    def _mode(self, sid: str) -> None:
        """Put an open session in another permission mode: ``{mode, result}``, the mode being the
        one it is in afterwards; ``409`` with why when it did not change."""
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        raw = self._body()
        if raw is None:
            return None
        payload = json.loads(raw or b"{}")
        mode = payload.get("mode") if isinstance(payload, dict) else None
        if mode not in MODES:
            return self._error(
                400, "invalid_request", f'send {{"mode"}}: one of {", ".join(MODES)}'
            )
        data = self._run(["sessions", "mode", sid, mode, "--confirm-prod-write"])
        if data is None:
            return None
        said = str(data.get("result") or "")
        if data.get("changed") is not True or data.get("mode") != mode:
            return self._error(409, "not_changed", said or "the permission was not changed")
        return self._json(200, {"sid": sid, "mode": mode, "result": said})

    def _rename(self, sid: str) -> None:
        """Name a session, in Claude Code or Codex too; ``409`` with why when it is refused."""
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        raw = self._body()
        if raw is None:
            return None
        payload = json.loads(raw or b"{}")
        name = payload.get("name") if isinstance(payload, dict) else None
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not name or len(name) > MAX_NAME:
            return self._error(
                400, "invalid_request", f'send {{"name"}}: 1 to {MAX_NAME} characters'
            )
        data = self._run(["sessions", "rename", "--confirm-prod-write", sid, "--", name])
        if data is None:
            return None
        if not data.get("renamed"):
            return self._error(409, "not_renamed", str(data.get("result") or "it was not renamed"))
        return self._json(200, {"sid": sid, "name": name, "result": data.get("result") or ""})

    def _act(self, action: str, sid: str) -> None:
        if not SID.match(sid):
            return self._error(
                400, "invalid_request", "a session id is letters, digits and -, 4 to 64"
            )
        args = [sid if part == "{sid}" else part for part in ACTIONS[action]]
        if action in ("archive", "delete") and "close=1" in self.path.partition("?")[2].split("&"):
            args.append("--close")
        if action == "open":
            # Refused, it fails with why: open already, gone, or no terminal to open it in.
            data, status, code, why = self._ask(args)
            if status:
                refused = code == "sessions_failed"
                return self._error(*((409, "refused") if refused else (status, code)), why)
            where = data.get("where") if isinstance(data, dict) else None
            return self._json(200, {"action": action, "sid": sid, "result": where or "opened"})
        data = self._run(args, COMPACT_TIMEOUT if action == "compact" else SESSIONS_TIMEOUT)
        if data is not None:
            said = data.get("result") if isinstance(data, dict) else None
            if action in DONE and isinstance(data, dict) and data.get(DONE[action]) is False:
                return self._error(409, "refused", str(said or f"{action} was refused"))
            if action == "close":
                # Its answer is words alone, a refusal's too: whether it is open is asked again.
                live = self._run(["sessions", "list", "--live", "--limit", str(LIST_LIMIT)])
                if live is None:
                    return None
                if any(str(one.get("sid") or "").startswith(sid) for one in live):
                    return self._error(409, "refused", str(said or "it is still open"))
            self._json(200, {"action": action, "sid": sid, "result": said or ""})
        return None

    def _ask(
        self, args: list[str], timeout: int | None = None, given: str | None = None
    ) -> tuple[Any, int, str, str]:
        """The session manager's `--json` answer: its data and no status, or an HTTP status, a
        code and why there is none. ``given`` goes to its input: a person's words are not left
        among the arguments, which every process can read."""
        if args[0] == "sessions":
            args = [*self.settings.sessions, *args[1:]]
        command = [*self.settings.sessions_command, "--json", *args]
        limit = timeout or SESSIONS_TIMEOUT
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, timeout=limit, check=False, input=given
            )
        except FileNotFoundError:
            return (
                None,
                502,
                "sessions_unavailable",
                f"{command[0]!r} is not installed here; set SESSIONS_API_SESSIONS_COMMAND",
            )
        except subprocess.TimeoutExpired:
            return None, 504, "sessions_timeout", f"the session manager took over {limit}s"
        try:
            envelope = json.loads(done.stdout)
        except ValueError:
            envelope = {}
        if done.returncode == 0 and envelope.get("ok"):
            return envelope.get("data"), 0, "", ""
        message = envelope.get("message") or (done.stderr.strip().splitlines() or ["no answer"])[-1]
        if done.returncode == 4:
            return None, 404, "unknown_session", message
        return None, 502, "sessions_failed", message

    def _run(self, args: list[str], timeout: int | None = None, given: str | None = None) -> Any:
        """The answer's data, or None once an error was sent."""
        data, status, code, why = self._ask(args, timeout, given)
        if status:
            self._error(status, code, why)
        return data

    def _allowed(self) -> bool:
        given = self.headers.get("Authorization", "")
        expected = f"Bearer {self.settings.token}"
        return hmac.compare_digest(given.encode(), expected.encode())

    def _key(self, raw: str) -> str | None:
        if KEY.match(raw):
            return raw
        self._error(400, "invalid_request", "a chat key is letters, digits, - and _, at most 64")
        return None

    def _body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self._error(413, "too_large", f"a body is at most {MAX_BODY} bytes")
            return None
        raw = self.rfile.read(length)
        try:
            json.loads(raw or b"{}")
        except ValueError:
            self._error(400, "invalid_request", "the body is not JSON")
            return None
        return raw

    def _forward(self, method: str, path: str, body: bytes | None) -> None:
        request = urllib.request.Request(
            self.settings.channel_url + path,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.settings.channel_key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream, application/json",
            },
        )
        try:
            answer = urllib.request.urlopen(request, timeout=CHANNEL_TIMEOUT)  # noqa: S310
        except urllib.error.HTTPError as refused:
            # The channel's own refusal ({"error": {...}}), passed on as it said it.
            with refused:
                return self._raw(refused.code, refused.headers.get("Content-Type"), refused.read())
        except (urllib.error.URLError, OSError) as exc:
            return self._error(
                502, "channel_unreachable", f"the agent channel did not answer: {exc}"
            )
        with answer:
            kind = answer.headers.get("Content-Type", "application/json")
            if "event-stream" not in kind:
                return self._raw(answer.status, kind, answer.read())
            self.send_response(answer.status)
            self._cors()
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                while chunk := answer.readline():
                    self.wfile.write(chunk)
                    if chunk in (b"\n", b"\r\n"):
                        self.wfile.flush()
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the app went away; the channel finishes the turn on its own
        return None

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept")

    def _raw(self, status: int, kind: str | None, payload: bytes) -> None:
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", kind or "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, payload: Any) -> None:
        self._raw(status, "application/json", json.dumps(payload).encode())

    def _error(self, status: int, code: str, message: str) -> None:
        self._json(status, {"error": {"code": code, "message": message, "retryable": False}})

    def log_message(self, format: str, *args: object) -> None:
        sys.stderr.write(f"{self.address_string()} {format % args}\n")


class DualStack(ThreadingHTTPServer):
    """`::` answers IPv4 too: a phone may reach the machine either way."""

    address_family = socket.AF_INET6
    daemon_threads = True

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def _shaper(settings: Settings) -> Any:
    """Rows of events as the list gives them; the channel's chats asked again every so often."""
    kept: dict[str, Any] = {"at": -CHATS_KEPT, "chats": {}}

    def shape(row: dict[str, Any]) -> dict[str, Any]:
        if time.monotonic() - kept["at"] > CHATS_KEPT:
            kept["chats"] = {
                bare(one["session_id"]): {"key": one["key"], "model": one["model"]}
                for one in chats_of(settings)
            }
            kept["at"] = time.monotonic()
        return listed(row, kept["chats"])

    return shape


def build(settings: Settings, host: str, port: int) -> ThreadingHTTPServer:
    handler = type(
        "BoundHandler",
        (Handler,),
        {
            "settings": settings,
            "hub": Hub(list(settings.sessions_command), _shaper(settings), settings.sessions),
            "sends": Sends(),
            "starts": Sends(),
            "connecting": threading.Lock(),
            "files": chat_files.Files(
                settings.files_folder.expanduser(), settings.transcribe_command
            ),
            "voice": speech.Voice(
                settings.speech_command, settings.files_folder.expanduser().parent / "speech"
            ),
        },
    )
    if ":" in host:
        return DualStack((host, port), handler)
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sessions-api", description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default="127.0.0.1", help="'::' for the home network")
    parser.add_argument("--port", type=int, default=8771)
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_environ(os.environ)
    except Unconfigured as missing:
        print(f"sessions-api: set {missing} (see packages/sessions-api/README.md)", file=sys.stderr)
        return 2
    server = build(settings, args.host, args.port)
    print(
        f"sessions-api on {args.host}:{args.port}, channel profile {settings.profile!r}",
        file=sys.stderr,
    )
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
