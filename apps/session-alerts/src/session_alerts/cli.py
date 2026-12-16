"""``session-alerts`` — tell a person that a session waits for them."""

from __future__ import annotations

import json
import shlex
import time
from typing import Annotated, Any

import typer
from notifiers import Notifier, chosen, runner
from opscore.config import Config
from opscore.errors import BridgeError
from opscore.output import Output, get_output, set_output

from session_alerts import config, words
from session_alerts.watch import Alerts, Told, Unread, waits

READ_TIMEOUT = 60.0

app = typer.Typer(
    name="session-alerts",
    help="Tell a person, once, that a session waits for them.",
    no_args_is_help=True,
)


@app.callback()
def _root(
    json_mode: Annotated[bool, typer.Option("--json", help="One JSON envelope.")] = False,
) -> None:
    """Options every command shares, before the subcommand."""
    set_output(Output(json_mode=json_mode))


def rows(command: str) -> list[dict[str, Any]]:
    done = runner.run(shlex.split(command), READ_TIMEOUT)
    if not done.ok:
        raise Unread(f"{command!r} exited {done.code}")
    try:
        found = json.loads(done.text)["data"]
    except (ValueError, KeyError, TypeError):
        raise Unread(f"{command!r} did not answer with a list") from None
    if not isinstance(found, list):
        raise Unread(f"{command!r} did not answer with a list")
    return [row for row in found if isinstance(row, dict)]


def _place(found: Config) -> Notifier:
    place = chosen(found, config.PREFIX, required=True)
    assert place is not None
    return place


def _alerts(found: Config) -> Alerts:
    return Alerts(
        read=lambda: rows(found["command"]),
        place=_place(found),
        told=Told(config.state_file()),
        say=lambda text: print(text, flush=True),
        clock=time.monotonic,
        settle=found["settle_seconds"],
        language=found["language"],
        link=found["link"],
    )


@app.command()
def serve() -> None:
    """Look every few seconds and tell each wait once. Runs until it is stopped."""
    found = config.load()
    alerts = _alerts(found)
    while True:
        alerts.look()
        time.sleep(found["poll_seconds"])


@app.command()
def status() -> None:
    """Who waits now, and whether a push can arrive. Sends nothing."""
    found = config.load()
    place = _place(found)
    try:
        now = waits(rows(found["command"]))
    except Unread as why:
        raise BridgeError(str(why)) from None
    reach = {True: "reachable", False: "not reachable", None: "reachability unknown"}
    data = {
        "waiting": [{"sid": w.sid, "name": w.name, "kind": w.kind} for w in now],
        "notifier": place.kind,
        "reachable": place.reachable(),
    }
    lines = [words.one(w.name, w.kind, found["language"]) for w in now] or ["nobody waits"]
    lines.append(f"notifier: {place.kind}, {reach[place.reachable()]}")
    get_output().result(data, human="\n".join(lines))


@app.command()
def test(
    link: Annotated[str, typer.Option("--link", help="What a tap opens.")] = "",
    text: Annotated[str, typer.Option("--text", help="What it says.")] = "session-alerts: a test",
) -> None:
    """Send one push now, to see that it arrives and what a tap on it does."""
    if why := _place(config.load()).send(text, link):
        raise BridgeError(f"not sent: {why}")
    get_output().result({"sent": link or text}, human="sent")


def main() -> None:
    from opscore.cli import run

    run(app)
