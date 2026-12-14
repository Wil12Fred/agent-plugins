"""What every command group shares: options, and the session manager as this command runs it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any

import typer
from agent_sessions import cli_common as manager_common
from agent_sessions import core as manager_core
from agent_sessions import settings as settings_mod
from agent_sessions.core import Core
from agent_sessions.sessions import Sessions
from agent_sessions.settings import Settings
from opscore.errors import ConfigError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

from slackbridge.channel import SlackChannel

DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Rehearse: show what would run, change nothing.")
]
ConfirmOption = Annotated[
    bool, typer.Option("--confirm-prod-write", help="Actually perform the action.")
]
ChannelOption = Annotated[
    str | None, typer.Option("--channel", help="Slack channel id (default: SLACK_CHANNEL_ID).")
]
JsonOption = Annotated[
    bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
]
AppOption = Annotated[
    str | None, typer.Option("--app", help="Which Slack app, when the apps file has several.")
]
SidArgument = Annotated[str, typer.Argument(help="Full session id or a unique prefix.")]

KEY = SlackChannel.key
OPTIONS: Mapping[str, Any] = {"channels": (KEY,)}
"""This command serves Slack alone, whatever other channel plugins are installed."""
DEFAULTS: Mapping[str, Any] = {"command": "slack-bridge"}
"""The program a worker is told to run to record an item, unless configured."""


def json_after(json_mode: bool) -> None:
    """Honour ``--json`` given after the subcommand, as well as before it."""
    if json_mode:
        set_output(Output(json_mode=True, quiet=get_output().quiet))


def settings() -> Settings:
    return settings_mod.load(OPTIONS, defaults=DEFAULTS)


def build() -> Core:
    """The whole session manager, with the routes validated."""
    return manager_core.build(OPTIONS, defaults=DEFAULTS, seams=manager_common.current())


def sessions() -> Sessions:
    """Sessions alone: a routes file that does not validate must not stop a listing."""
    return manager_core.sessions_only(settings(), manager_common.current())


def channels_of(core: Core) -> list[SlackChannel]:
    """The Slack apps as the session manager loaded them."""
    found = [c for c in core.registry.channels() if isinstance(c, SlackChannel)]
    if found:
        return found
    problems = "; ".join(f"{f.name}: {f.problem}" for f in core.registry.all() if f.problem)
    raise ConfigError("the slack channel plugin is not in use", detail=problems or "reinstall it")


def channel_of(core: Core) -> SlackChannel:
    """The Slack plugin as the session manager loaded it; the first app, when there are several."""
    return channels_of(core)[0]


def chosen(app: str | None = None) -> SlackChannel:
    """The app a one-shot command acts as: the one named, or the only one there is."""
    found = SlackChannel().several()
    if app:
        found = tuple(c for c in found if c.spec is not None and c.spec.name == app)
        if not found:
            raise ConfigError(f"no Slack app {app!r}", detail="`slack-bridge apps list`")
    if len(found) > 1:
        names = ", ".join(c.spec.name for c in found if c.spec)
        raise ConfigError("several Slack apps: say which with --app", detail=f"one of: {names}")
    return found[0]


def require_channel(
    found: Settings, override: str | None = None, slack: SlackChannel | None = None
) -> str:
    """The target channel id, preferring an explicit override."""
    slack = slack or chosen()
    control = found.with_channels([slack]).control_channel(slack.key)
    channel = (override or control).strip()
    if not channel:
        raise ConfigError("no Slack channel: pass --channel or set SLACK_CHANNEL_ID in .env")
    return channel


def mention(found: Settings, slack: SlackChannel | None = None) -> str:
    """``<@USERID> `` prefix so the human is notified even inside a thread."""
    slack = slack or chosen()
    user = found.with_channels([slack]).mention_user(slack.key)
    return f"<@{user}> " if user else ""


def permitted(
    consequence: Consequence,
    action: str,
    target: str,
    rehearsal: Mapping[str, Any],
    *,
    dry_run: bool,
    confirm: bool,
    say: bool = False,
) -> bool:
    """The write guard. A ``--dry-run`` that prints nothing is indistinguishable from a crash to
    a ``--json`` caller: the envelope is the contract, rehearsal included."""
    intent = WriteIntent(action=action, target=target, consequence=consequence)
    if check_write(intent, dry_run=dry_run, confirmed=confirm):
        return True
    data = dict(rehearsal)
    if say:
        data["would"] = intent.describe()
    get_output().result(data)
    return False
