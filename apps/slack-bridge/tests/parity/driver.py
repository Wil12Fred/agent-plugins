"""Run a scripted corpus through one side, old or new, and write what it did.

``python driver.py old|new corpus.json out.json work-directory`` under that side's own
environment. Each scenario runs in a process of its own, in a home of its own, against fake
programs, a fake Slack and a fake clock; every Slack call, every program run, every answer to
a button or command, and every file written is recorded.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import io
import json
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
import types
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import slack_sdk.web.client
from slack_bolt import BoltRequest
from slack_sdk.errors import SlackApiError
from slack_sdk.web.slack_response import SlackResponse
from slack_sdk.webhook import WebhookClient

NOW = 1796300000.0
QUIET = {
    ("claude", "agents"),
    ("tmux", "has-session"),
    ("tmux", "list-panes"),
    ("tmux", "capture-pane"),
    ("tmux", "show-environment"),
    ("pgrep", "-f"),
}
"""Reads: how often a side looks is its own business; what it does is compared."""


class Stop(BaseException):
    """Ends a loop that has no end."""


class Trace:
    """What one scenario did, stream by stream."""

    def __init__(self) -> None:
        self.streams: dict[str, list[Any]] = {
            k: [] for k in ("slack", "answers", "downloads", "cli", "errors")
        }

    def add(self, stream: str, *what: Any) -> None:
        self.streams[stream].append(list(what))


class Slack:
    """The workspace: threads and channels a scenario describes, and everything sent to it."""

    def __init__(self, trace: Trace, world: dict[str, Any]) -> None:
        self.trace, self.world = trace, world
        self.sent = 0
        self.calls: dict[str, int] = {}

    def call(self, client: Any, method: str, **kw: Any) -> SlackResponse:
        values: dict[str, Any] = {}
        for part in ("params", "data", "json"):
            values.update(kw.get(part) or {})
        values = {
            k: v for k, v in values.items() if v is not None and k not in ("token", "team_id")
        }
        if isinstance(values.get("blocks"), str):
            values["blocks"] = json.loads(values["blocks"])
        identity = {"xoxb": "bot", "xoxp": "user"}.get(str(client.token)[:4], "?")
        data = self.answer(client, method, identity, values)
        return SlackResponse(
            client=client,
            http_verb="POST",
            api_url=method,
            req_args={},
            data={"ok": True, **data},
            headers={},
            status_code=200,
        )

    def answer(
        self, client: Any, method: str, identity: str, values: dict[str, Any]
    ) -> dict[str, Any]:
        if method == "auth.test":
            if identity == "bot":
                return {"user_id": "U0BRIDGEBOT", "bot_id": "B0BRIDGE", "team_id": "T0"}
            return {"user_id": "U0OPERATOR", "team_id": "T0"}
        self.trace.add("slack", method, identity, values)
        self.calls[method] = self.calls.get(method, 0) + 1
        if self.calls[method] in self.world.get("fail", {}).get(method, []):
            raise SlackApiError("scripted", {"ok": False, "error": "scripted_failure"})
        if method == "conversations.replies":
            thread = self.world.get("threads", {}).get(values["ts"], [])
            if values.get("oldest"):
                found = [m for m in thread if m["ts"] >= values["oldest"]]
            else:
                found = thread
            return {"messages": json.loads(json.dumps(found[: int(values.get("limit", 100))]))}
        if method == "conversations.history":
            if values["channel"] in self.world.get("unreadable", []):
                raise SlackApiError("scripted", {"ok": False, "error": "not_in_channel"})
            pages = self.world.get("history", {}).get(values["channel"], [[]])
            page = int(values.get("cursor") or 0)
            follow = str(page + 1) if page + 1 < len(pages) else ""
            return {
                "messages": json.loads(json.dumps(pages[page])),
                "response_metadata": {"next_cursor": follow},
            }
        if method in ("chat.postMessage", "chat.update"):
            self.sent += 1
            return {"ts": f"1796310000.{self.sent:06d}"}
        return {}


class Clock:
    """Wall and monotonic time, moved by sleeping; what happens meanwhile is scripted."""

    def __init__(self, meanwhile: dict[str, Any], world: Path) -> None:
        self.now, self.sleeps, self.meanwhile, self.world = NOW, 0, meanwhile, world
        self.limit: int | None = None

    def time(self) -> float:
        return self.now

    def monotonic(self) -> float:
        return self.now - NOW + 1000.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.sleeps += 1
        if self.limit is not None and self.sleeps > self.limit:
            raise Stop
        change = self.meanwhile.get(str(self.sleeps))
        if change:
            apply(self.world, change)


def apply(world: Path, change: dict[str, Any]) -> None:
    """``state``: keys of the fake programs' state; ``files``: text by path; ``append``."""
    state = json.loads((world / "state.json").read_text())
    state.update(change.get("state", {}))
    (world / "state.json").write_text(json.dumps(state))
    for mode, key in (("w", "files"), ("a", "append")):
        for name, text in change.get(key, {}).items():
            path = world / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, mode) as out:
                out.write(text.replace("<W>", str(world)))
            os.utime(path, (NOW - 3600, NOW - 3600))


def patch_slackctl(trace: Trace, slack: Slack, scenario: dict[str, Any]) -> None:
    """The same fake Slack behind the new side's client, at the same two boundaries: a method
    called and a file fetched."""
    from opscore.errors import ApiError
    from slackctl import client, files

    def call(self: Any, method: str, args: dict[str, Any], *, reads: bool) -> dict[str, Any]:
        try:
            return dict(slack.call(self, method, params=args).data)  # type: ignore[arg-type]
        except SlackApiError as exc:
            raise ApiError(f"{method}: {exc.response['error']}") from None

    def fetch(url: str, token: str, limit: int) -> bytes:
        trace.add("downloads", url, bool(token))
        body = scenario.get("downloads", {}).get(url)
        if body is None:
            raise OSError("HTTP Error 404")
        return str(body).encode()

    client.Slack.call = call  # type: ignore[method-assign, assignment]
    files.fetch = fetch  # type: ignore[assignment]


def patch(trace: Trace, slack: Slack, clock: Clock, scenario: dict[str, Any]) -> None:
    slack_sdk.web.client.WebClient.api_call = lambda self, m, **kw: slack.call(self, m, **kw)  # type: ignore[method-assign]

    with contextlib.suppress(ImportError):  # the reference has no slackctl
        patch_slackctl(trace, slack, scenario)

    def respond(self: Any, body: dict[str, Any], *_: Any, **__: Any) -> Any:
        trace.add("answers", "respond", body)

    WebhookClient.send_dict = respond  # type: ignore[method-assign]
    # Waiting for a real child is real time: spun with the fake clock, a slow machine moved it.
    subprocess.time = types.SimpleNamespace(sleep=time.sleep, monotonic=time.monotonic)  # type: ignore[attr-defined]
    time.time, time.monotonic, time.sleep = clock.time, clock.monotonic, clock.sleep  # type: ignore[assignment]
    strftime, localtime = time.strftime, time.localtime
    time.strftime = lambda fmt, t=None: strftime(fmt, t or localtime(clock.now))  # type: ignore[assignment, misc]
    numbers = iter(range(1, 1000))
    uuid.uuid4 = lambda: uuid.UUID(int=(0x0BADCAFE << 96) + next(numbers))  # type: ignore[assignment]

    def submit(self: Any, fn: Callable[..., Any], *a: Any, **kw: Any) -> Any:
        future: concurrent.futures.Future[Any] = concurrent.futures.Future()
        try:
            future.set_result(fn(*a, **kw))
        except Exception as exc:  # noqa: BLE001
            trace.add("errors", type(exc).__name__, str(exc))
            future.set_exception(exc)
        return future

    concurrent.futures.ThreadPoolExecutor.submit = submit  # type: ignore[method-assign]

    def start(self: threading.Thread) -> None:
        target = getattr(self, "_target", None)
        if target is None or getattr(target, "__name__", "") == "poll":
            return  # the progress poller runs until the answer is there, which here it is
        try:
            target(*self._args, **self._kwargs)  # type: ignore[attr-defined]
        except Stop:
            raise
        except Exception as exc:  # noqa: BLE001
            trace.add("errors", type(exc).__name__, str(exc))

    threading.Thread.start = start  # type: ignore[method-assign]
    threading.Thread.join = lambda self, timeout=None: None  # type: ignore[method-assign]

    class Opener:
        def open(self, request: Any, *_: Any, **__: Any) -> Any:
            url = getattr(request, "full_url", request)
            trace.add("downloads", url, "Authorization" in getattr(request, "headers", {}))
            body = scenario.get("downloads", {}).get(url)
            if body is None:
                raise OSError("HTTP Error 404")
            return contextlib.closing(io.BytesIO(body.encode()))

    urllib.request.build_opener = lambda *_: Opener()  # type: ignore[assignment, return-value]


class Old:
    """The code before the split into products."""

    def __init__(self) -> None:
        self.boot()

    def boot(self) -> None:
        from slackbridge import alerts, bolt_app
        from slackbridge.listeners import messages

        alerts._store = None
        alerts._launched.clear()
        alerts._failure_notices.clear()
        messages._processed.clear()
        self.alerts = alerts
        self.app, self.config = bolt_app.build_app()
        self.log = logging.getLogger("slackbridge.alerts")

    def start_up(self) -> None:
        self.alerts.start_backfill(self.app.client, self.config, self.log)

    def drain(self) -> None:
        if self.config.routes():
            self.alerts.drain(self.config, self.alerts.store_for(self.config), self.log)

    def watch(self) -> None:
        from slackbridge import watchdog

        watchdog.start(self.app.client, self.config.channel_id, interval=600)

    def mcp(self, name: str, arguments: dict[str, Any]) -> Any:
        from slackbridge import mcp_server

        return mcp_server._call(name, arguments, self.config)

    def mcp_tools(self) -> Any:
        from slackbridge import mcp_server

        return mcp_server.TOOLS


class New:
    """The session manager with Slack as its channel."""

    def __init__(self) -> None:
        self.boot()

    def boot(self) -> None:
        from agent_sessions import service

        from slackbridge import bolt_app, cli_common

        self.core = cli_common.build()
        self.channel = cli_common.channel_of(self.core)
        self.service = service
        self.app = bolt_app.build_app(self.channel, service.handler(self.core, self.channel))

    def start_up(self) -> None:
        if self.core.routes.routes:
            self.service.start_up(self.core)

    def drain(self) -> None:
        if self.core.routes.routes:
            self.service.drain_once(self.core, logging.getLogger("x"))

    def watch(self) -> None:
        from functools import partial

        from agent_sessions.watchdog import Watchdog

        where = self.core.settings.control_channel(self.channel.key)
        dog = Watchdog(self.core.sessions, partial(self.channel.post, where))
        dog.run(600, time.sleep)

    def mcp(self, name: str, arguments: dict[str, Any]) -> Any:
        from agent_sessions import routes

        from slackbridge import mcp_server

        watched = routes.watched(self.core.settings, self.channel.key)
        allowed = mcp_server.Access(self.channel.config, watched)
        return mcp_server._call(name, arguments, allowed)

    def mcp_tools(self) -> Any:
        from slackbridge import mcp_server

        return mcp_server.TOOLS


def bolt(side: Any, trace: Trace, body: dict[str, Any]) -> None:
    response = side.app.dispatch(BoltRequest(body=body, mode="socket_mode"))
    trace.add("answers", "ack", response.status, response.body)


def run_cli(trace: Trace, argv: list[str]) -> None:
    from opscore import output
    from opscore.cli import run

    from slackbridge.cli import app

    output._current.set(None)
    out, err = io.StringIO(), io.StringIO()
    code: Any = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            run(app, argv)
        except SystemExit as exc:
            code = exc.code or 0
    shown: Any = out.getvalue()
    with contextlib.suppress(ValueError):
        shown = json.loads(shown)
    trace.add("cli", argv, code, shown)


def surface() -> list[str]:
    """Every command, with its options and arguments."""
    import typer

    from slackbridge.cli import app

    found: list[str] = []

    def walk(one: Any, path: str) -> None:
        for param in one.params:
            names = " ".join(sorted([*param.opts, *param.secondary_opts]))
            need = "required" if param.required else "optional"
            found.append(f"{path or 'root'}: {names} ({need})")
        for name, sub in getattr(one, "commands", {}).items():
            found.append(f"{path} {name}".strip())
            walk(sub, f"{path} {name}".strip())

    walk(typer.main.get_command(app), "")
    return sorted(found)


def step(side: Any, trace: Trace, world: Path, clock: Clock, one: dict[str, Any]) -> Any:
    [(kind, value)] = one.items()
    if kind == "event":
        bolt(side, trace, {"type": "event_callback", "team_id": "T0", "event": value})
    elif kind == "command":
        base = {"team_id": "T0", "response_url": "https://hooks.slack.com/x", "trigger_id": "t"}
        bolt(side, trace, {**base, **value})
    elif kind in ("action", "view"):
        base = {"team": {"id": "T0"}, "trigger_id": "t"}
        if kind == "action":
            base |= {"type": "block_actions", "response_url": "https://hooks.slack.com/x"}
        else:
            base |= {"type": "view_submission"}
        bolt(side, trace, {**base, **value})
    elif kind == "cli":
        run_cli(trace, value)
    elif kind == "surface":
        for line in surface():
            trace.add("cli", line)
    elif kind == "mcp":
        try:
            trace.add("answers", "mcp", side.mcp(*value))
        except Exception as exc:  # noqa: BLE001
            trace.add("answers", "mcp error", str(exc))
    elif kind == "mcp_tools":
        trace.add("answers", "mcp tools", side.mcp_tools())
    elif kind == "change":
        apply(world, value)
    elif kind == "wait":
        clock.now += value
    elif kind == "restart":
        side.boot()
    elif kind == "watch":
        clock.limit = clock.sleeps + int(value)
        with contextlib.suppress(Stop):
            side.watch()
        clock.limit = None
    else:
        getattr(side, kind)()


def files(world: Path) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for name in ("home/state/alerts.json", "home/state/items.json"):
        path = world / name
        if path.is_file():
            found[name] = path.read_text()
            with contextlib.suppress(ValueError):
                found[name] = json.loads(found[name])
    inbox = world / "home/.claude/vscode-inbox.jsonl"
    if inbox.is_file():
        found["inbox"] = [json.loads(line) for line in inbox.read_text().splitlines()]
    attachments = world / "home/.cache/slackbridge/attachments"
    if attachments.is_dir():
        found["attachments"] = {
            str(p.relative_to(attachments)): p.read_text()
            for p in sorted(attachments.rglob("*"))
            if p.is_file()
        }
    return found


def programs(world: Path) -> list[Any]:
    path = world / "programs.jsonl"
    if not path.is_file():
        return []
    ran = [json.loads(line) for line in path.read_text().splitlines()]
    return [r for r in ran if tuple(r[:2]) not in QUIET]


def prepare(world: Path, scenario: dict[str, Any]) -> None:
    for name in ("bin", "home/.claude", "home/state", "project"):
        (world / name).mkdir(parents=True)
    program = Path(__file__).with_name("fake_program.py")
    for name in scenario.get("programs", ["claude", "codex", "tmux", "pgrep"]):
        target = world / "bin" / name
        target.write_text(f"#!{sys.executable} -ESs\n" + program.read_text())
        target.chmod(0o755)
    (world / "state.json").write_text("{}")
    apply(world, scenario["setup"])
    os.environ.clear()
    os.environ.update(
        {
            "PARITY_WORLD": str(world),
            "HOME": str(world / "home"),
            "USER": "operator",
            "PATH": str(world / "bin"),
            "TZ": "UTC",
            "LANG": "C.UTF-8",
            "COLUMNS": "200",
            "CLAUDE_HOME": str(world / "home/.claude"),
            "CODEX_HOME": str(world / "home/.codex"),
            "XDG_CONFIG_HOME": str(world / "home/.config"),
            "OPSCORE_ENV_FILE": str(world / "none.env"),
            **{k: v.replace("<W>", str(world)) for k, v in scenario["env"].items()},
        }
    )
    time.tzset()
    os.chdir(world / "project")


def run_one(which: str, scenario: dict[str, Any], world: Path) -> dict[str, Any]:
    prepare(world, scenario)
    trace = Trace()
    slack = Slack(trace, scenario.get("slack", {}))
    clock = Clock(scenario.get("meanwhile", {}), world)
    patch(trace, slack, clock, scenario)
    try:
        side: Any = None
        if not scenario.get("no_service"):
            side = {"old": Old, "new": New}[which]()
        for one in scenario["steps"]:
            step(side, trace, world, clock, one)
    except BaseException as exc:  # noqa: BLE001 - a scenario that breaks is a difference
        last = traceback.extract_tb(exc.__traceback__)[-1]
        trace.add("errors", "scenario", type(exc).__name__, str(exc), last.name)
    found = {**trace.streams, "programs": programs(world), "files": [files(world)]}
    text = json.dumps(found, ensure_ascii=False, sort_keys=True).replace(str(world), "<W>")
    shown: dict[str, Any] = json.loads(text)
    return shown


def main() -> None:
    which, corpus, out, work = sys.argv[1:5]
    scenarios: dict[str, Any] = json.loads(Path(corpus).read_text())
    logging.disable(logging.CRITICAL)
    results: dict[str, Any] = {}
    for name, scenario in scenarios.items():
        world = Path(work) / name
        result = world.with_suffix(".json")
        world.mkdir(parents=True)
        child = os.fork()
        if child == 0:
            try:
                result.write_text(json.dumps(run_one(which, scenario, world)))
            finally:
                os._exit(0)
        os.waitpid(child, 0)
        results[name] = json.loads(result.read_text()) if result.is_file() else {"died": [[name]]}
    Path(out).write_text(json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
