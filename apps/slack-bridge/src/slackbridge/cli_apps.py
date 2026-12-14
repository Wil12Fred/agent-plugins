"""``slack-bridge apps``: the Slack apps this bridge runs."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from opscore.errors import BridgeError, ConfigError
from opscore.output import get_output
from slackctl import config as slack_tokens
from slackctl.client import Slack

from slackbridge import apps as faces
from slackbridge import destinations, manifest, running
from slackbridge.running import AppSpec, Running

app = typer.Typer(name="apps", help="The Slack apps this bridge runs.", no_args_is_help=True)


def configured() -> Running:
    found = running.load()
    if found is None:
        raise ConfigError(
            f"no apps file: {running.path()}",
            detail="without one there is a single app, from the SLACK_* variables "
            "(`slack-bridge check`); `slack-bridge apps example` shows the file",
        )
    return found


def validate(found: Running) -> None:
    """Refuse what the file alone cannot show: a destination or a package that is not there, a
    token that is missing, two apps with the same slash commands."""
    owner: dict[str, str] = {}
    for spec in found.apps:
        for target in set(spec.events.values()) - {running.SESSIONS, running.NOWHERE}:
            destinations.find(target, found.addresses)
            if target in found.addresses and not slack_tokens.secret(
                found.addresses[target].secret
            ):
                raise ConfigError(f"destination {target!r}: its secret is empty or missing")
        face = faces.find(spec.surface)
        for command in face.commands if face else ():
            name = f"/{spec.command_prefix}{command}"
            if other := owner.get(name):
                raise ConfigError(
                    f"apps {other!r} and {spec.name!r} both answer {name}",
                    detail="a workspace keeps one command of each name: set command_prefix",
                )
            owner[name] = spec.name
        for identity in ("bot", "app"):
            slack_tokens.token(identity, spec.name)


def _probe(spec: AppSpec) -> dict[str, str]:
    """Ask Slack whether each token is accepted. Opens no connection."""
    said: dict[str, str] = {}
    for identity, method in (("bot", "auth.test"), ("app", "apps.connections.open")):
        try:
            answer = Slack(slack_tokens.token(identity, spec.name)).call(method, {}, reads=True)
            said[identity] = "accepted"
            if identity == "bot" and answer.get("user_id") != spec.bot_user_id:
                said[identity] = f"accepted, but bot_user_id should be {answer.get('user_id')}"
        except BridgeError as exc:
            said[identity] = exc.message
    return said


@app.command("list")
def apps_list(
    probe: Annotated[
        bool, typer.Option("--probe", help="Ask Slack whether each app's tokens are accepted.")
    ] = False,
) -> None:
    """Each app: its channel key, who may use it and where its events go. Never a token."""
    found = configured()
    rows: list[dict[str, Any]] = []
    for spec in found.apps:
        row: dict[str, Any] = {
            "name": spec.name,
            "key": spec.key,
            "control_channel": spec.control_channel,
            "allowed_users": sorted(spec.allowed_users) or "nobody",
            "surface": spec.surface or "(the only one installed)",
            "events": dict(spec.events),
        }
        if probe:
            row["slack"] = _probe(spec)
        rows.append(row)
    validate(found)
    get_output().result({"file": str(found.path), "apps": rows})


@app.command("example")
def apps_example() -> None:
    """A commented apps file."""
    print(running.EXAMPLE, end="")


@app.command("manifest")
def apps_manifest(
    name: Annotated[str, typer.Argument(help="An app of the file.")],
    shown: Annotated[
        str, typer.Option("--shown-as", help="Its name in Slack; default: the same.")
    ] = "",
) -> None:
    """The app's manifest, from what it runs: commands, Home, events and scopes.

    Create it with `slackctl apps.manifest.create -F manifest=@file --confirm-prod-write`, or
    paste it in Slack's app page.
    """
    spec = next((s for s in configured().apps if s.name == name), None)
    if spec is None:
        raise ConfigError(f"no app {name!r} in {running.path()}")
    if strange := manifest.unknown(spec.events):
        get_output().warn(
            f"add the scopes of {', '.join(strange)} by hand: they are not known here"
        )
    get_output().result(manifest.of(spec, faces.find(spec.surface), shown or name))
