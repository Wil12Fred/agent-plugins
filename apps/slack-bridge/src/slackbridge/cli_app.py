"""``slack-bridge`` — Slack in front of the session manager.

* **one-shot commands**: list sessions, read a session's last answer, dispatch an instruction,
  read or process the replies in a Slack thread, purge the control channel;
* **``slack-bridge serve``**: the long-running Socket Mode listener that does all of that as
  messages arrive. It is a service, not a one-shot: it does not return.

Operational facts that must not be lost:

* the bridge posts as the **bot** (``SLACK_BOT_TOKEN``, ``xoxb-…``), never as the user
  (``SLACK_TOKEN``, ``xoxp-…``): with a user token its posts look like the human's;
* access is an **allowlist by Slack user id** (``SLACK_ALLOWED_USER_IDS``);
* a reply that is **just a session id** returns that session's last response; a reply whose
  **first token is a session id** sends the rest as an instruction;
* required bot scopes: ``users:read.email``, ``im:write``, ``chat:write``, ``im:history``.

Everything about sessions, routes, the ledger and workers is the session manager's and its plugins';
this command only keeps the names they have always had here.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Annotated, Any

import typer
from agent_sessions import cli_common as manager_common
from agent_sessions import cli_items, service
from agent_sessions import core as manager_core
from agent_sessions.ports import EVERYBODY, Engine, Message
from agent_sessions.settings import NOBODY
from opscore.env import project_root
from opscore.errors import ConfigError
from opscore.guard import Consequence
from opscore.output import Output, get_output, set_output
from opscore.secrets import redact

from slackbridge import (
    cli_apps,
    cli_common,
    cli_sessions,
    cli_slack,
    cli_workers,
    config,
    running,
)
from slackbridge.channel import SlackChannel
from slackbridge.cli_common import ConfirmOption, DryRunOption, permitted
from slackbridge.destinations import Sender

COMMAND = "slack-bridge"
"""What people type; ``slackbridge`` is its old name, kept for one release (pyproject)."""

app = typer.Typer(
    name=COMMAND,
    help="Slack in front of agent sessions: thread dispatch, alert routes, Socket Mode listener.",
    no_args_is_help=True,
)
config_app = typer.Typer(
    name="config", help="Configuration: what is in use, and a template.", no_args_is_help=True
)
for each in (
    cli_apps.app,
    cli_sessions.app,
    cli_slack.replies_app,
    cli_slack.channel_app,
    cli_items.app,
    cli_workers.routes_app,
    cli_workers.remote_app,
    cli_workers.worker_app,
    config_app,
):
    app.add_typer(each)


@app.callback()
def _root(
    json_mode: Annotated[
        bool,
        typer.Option("--json", help="Emit exactly one JSON envelope on stdout."),
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares.

    `--json` is the contract a script or an agent depends on: exactly one envelope on stdout,
    `{"ok": ..., "data": ...}`, and an exit code that means something. It lives here because a
    flag that exists on some commands and not others is one a caller cannot loop over.
    """
    set_output(Output(json_mode=json_mode, quiet=quiet))


# --- diagnosis ------------------------------------------------------------------------
def _requirement(row: dict[str, Any]) -> dict[str, Any]:
    found = bool(row.get("satisfied"))
    return {
        "requirement": row.get("program"),
        "level": str(row.get("level")),
        "satisfied": found,
        "binary": row.get("program") if found else None,
        "purpose": row.get("purpose"),
        "install": None if found else row.get("install"),
    }


@app.command("health")
def health() -> None:
    """Probe every installed engine, and report the external programs they need.

    A ``<engine>_ok`` of false is what a post-suspend logout looks like: the watchdog alerts
    the channel on exactly this flip. The programs are listed so "why did my reply do nothing"
    has an answer before you go looking in the logs.
    """
    sessions = cli_common.sessions()
    rows = {str(r.get("program")): r for e in sessions.engines() for r in e.requirements()}
    get_output().result(
        {
            **sessions.health(),
            "requirements": [_requirement(r) for r in rows.values()],
            "can_start": any(not service.blocked(e) for e in sessions.engines()),
        }
    )


def _ignored(message: Message) -> None:
    """What a message is handed to by an app that will never be connected."""


def _who(channel: SlackChannel) -> int | str:
    """How many may use an app; in words when it is none or all, which a number hides."""
    users = channel.spec.allowed_users if channel.spec else frozenset()
    return "everybody" if EVERYBODY in users else len(users) or "nobody"


@app.command("check")
def check() -> None:
    """Build the Bolt app offline and report the resolved configuration.

    Verifies the listener would start (tokens present, routes valid, handlers registered)
    **without opening a socket or calling Slack**. Tokens are only ever shown redacted.
    """
    from slackbridge.bolt_app import build_app

    core = cli_common.build()
    settings, found = core.settings, running.load()
    sender = Sender(found) if found else None
    if found:
        cli_apps.validate(found)

    def row(channel: SlackChannel) -> dict[str, Any]:
        cfg = channel.config
        return {
            "bot_token": redact(cfg.bot_token),
            "app_token": redact(cfg.app_token),
            "user_token": redact(cfg.user_token),
            "channel_id": settings.control_channel(channel.key) or None,
            "allowlisted_users": len(settings.allowed(channel.key) - NOBODY),
            "bot_user_id": cfg.bot_user_id or None,
            "new_session_cwd": str(settings.new_session_cwd),
            "required_scopes": list(config.REQUIRED_BOT_SCOPES),
            "listeners_registered": len(build_app(channel, _ignored, sender)._listeners),
        }

    channels = cli_common.channels_of(core)
    if found is None:
        get_output().result(row(channels[0]))
        return
    service.check(core)
    get_output().result(
        {
            "file": str(found.path),
            "apps": [
                {**row(c), "key": c.key, "events": dict(c.events), "allowlisted_users": _who(c)}
                for c in channels
            ],
        }
    )


# --- the service ----------------------------------------------------------------------
@app.command("serve")
def serve(
    log_level: Annotated[
        str, typer.Option("--log-level", help="DEBUG | INFO | WARNING | ERROR.")
    ] = "INFO",
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
    start_workers: Annotated[
        bool,
        typer.Option(
            "--start-workers/--no-start-workers",
            help="Start persistent workers before catch-up. Disable with a separate startup unit.",
        ),
    ] = True,
) -> None:
    """Run the Socket Mode listener until interrupted (long-running service).

    Starting the service IS the authorisation (individual dispatches are not re-confirmed),
    which is why the confirmation is required here, once, at start-up. It also keeps an MCP
    bridge from ever handing an agent a command that never returns.

    ``--dry-run`` builds the app and stops before connecting (same check as
    ``slack-bridge check``). Install it as a ``systemd --user`` unit;
    ``slack-bridge service-unit`` prints the unit.

    **It refuses to start when something required is missing**, naming all of it: found out one
    message at a time, that is indistinguishable, from Slack, from the agent ignoring you.
    Missing *optional* programs are announced.
    """
    from slackbridge.bolt_app import build_app

    settings = cli_common.settings()
    # Before the routes are read: with nothing installed, that is what to say.
    plugins = manager_core.registry(settings, manager_common.current())
    service.check_plugins(plugins)
    if not plugins.engines():
        raise ConfigError(
            "cannot serve: no plugin for agent_sessions.engines, so no session can be opened",
            detail="after an update the environment must be synced: run `uv sync --all-packages`; "
            "`agent-sessions plugins` lists what is found",
        )
    service.check_requirements(plugins)
    found = running.load()
    if found is None:
        cli_common.require_channel(settings)
    else:
        cli_apps.validate(found)
    core = cli_common.build()
    channels = cli_common.channels_of(core)
    target = ", ".join(core.settings.control_channel(c.key) for c in channels)

    def prove() -> None:
        """Every app's wiring is sound, and its tokens there, without opening a socket."""
        sender = Sender(found) if found else None
        for channel in channels:
            build_app(channel, _ignored, sender)

    if not permitted(
        Consequence.EXTERNAL,
        "run the Slack listener, dispatching every channel message to a session",
        target,
        {"channel": target, "would_serve": True, "connected": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        prove()
        return
    prove()  # a missing token stops it here, before anything is announced
    for channel in channels:
        channel.config.require_app_token()
    logging.basicConfig(level=getattr(logging, log_level.upper(), logging.INFO))
    if log_level.upper() != "DEBUG":  # a line per call to Slack hides what the service says
        logging.getLogger("httpx").setLevel(logging.WARNING)
    get_output().info("starting Socket Mode listener (Ctrl-C to stop)")
    service.serve(core, start_workers=start_workers)


def _program_dirs(engines: tuple[Engine, ...]) -> list[str]:
    """Where the engines' own programs are, when the unit's own ``PATH`` would not find them."""
    found: list[str] = []
    for engine in engines:
        for row in engine.requirements():
            path = shutil.which(str(row.get("program")))
            if path:
                found.append(str(Path(path).parent))
    home = str(Path.home())
    return [f"%h{d.removeprefix(home)}" if d.startswith(f"{home}/.local/") else d for d in found]


@app.command("service-unit")
def service_unit(
    binary_path: Annotated[
        str, typer.Option("--binary", help="Absolute path of the `slack-bridge` entry point.")
    ] = "",
    unit_name: Annotated[
        str, typer.Option("--unit-name", help="Name of the systemd unit to print.")
    ] = "slackbridge.service",
    env_file: Annotated[
        Path | None,
        typer.Option("--env-file", help="Absolute path of the .env the service must read."),
    ] = None,
) -> None:
    """Print the ``systemd --user`` unit that runs ``slack-bridge serve``.

    Emitted rather than written, so you read it before installing it.

    It resolves the real paths on *this* machine, which is the whole reason it is a command and
    not a file in the repository: an agent's program may be in `~/.local/bin` or under a
    **versioned** node directory, and a minimal systemd environment has neither on its `PATH`.
    """
    sessions = cli_common.sessions()
    root = project_root()
    binary = binary_path or shutil.which(COMMAND) or str(root / ".venv/bin" / COMMAND)
    # Without this the service starts from WorkingDirectory, finds no `.env`
    # there, and dies on a missing token — which looks like a broken build
    # rather than a missing path. Found by generating the unit and reading it.
    env_line = f"\nEnvironment=OPSCORE_ENV_FILE={env_file}" if env_file else ""
    path_entries = ["%h/.local/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    for folder in _program_dirs(sessions.engines()):
        if folder not in path_entries:
            path_entries.insert(1, folder)
    agents = "/".join(e.key.capitalize() for e in sessions.engines()) or "an agent"
    unit = f"""# systemd --user unit for the Slack Socket Mode listener.
# Install (one-time):
#   mkdir -p ~/.config/systemd/user
#   slack-bridge service-unit > ~/.config/systemd/user/{unit_name}
#   systemctl --user daemon-reload
#   systemctl --user enable --now {unit_name}
# Inspect:
#   systemctl --user status {unit_name}
#   journalctl --user -u {unit_name} -f
[Unit]
Description=Slack Socket Mode listener (dispatch thread replies to {agents})
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
# The agents' programs must be reachable: they may be in ~/.local/bin or under a versioned
# directory, and a minimal systemd environment has neither.
Environment=PATH={":".join(path_entries)}{env_line}
WorkingDirectory={root}
ExecStart={binary} serve --confirm-prod-write
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""
    out = get_output()
    if out.json_mode:
        out.result({"unit": unit})
        return
    typer.echo(unit)  # verbatim: Rich would re-wrap the unit and break the paths


@app.command("mcp")
def mcp() -> None:
    """Expose the bridge's safe Slack read/reply/edit tools over MCP stdio."""
    from slackbridge import mcp_server

    # Only where the routes point: a worker's tools must not need a worker runtime to start.
    mcp_server.serve(mcp_server.access())


# --- configuration --------------------------------------------------------------------
@config_app.command("show")
def config_show() -> None:
    """Every value in use and where it came from: Slack's own, then the session manager's."""
    settings, slack = cli_common.settings(), config.load()
    for warning in (*slack.config.warnings, *settings.warnings):
        get_output().warn(warning)
    rows = [
        {"product": name, **row}
        for name, found in ((config.NAME, slack.config.show()), ("agent-sessions", settings.show()))
        for row in found
    ]
    get_output().table(rows, columns=["product", "key", "value", "source", "deprecated"])


@config_app.command("example")
def config_example() -> None:
    """A commented configuration template of Slack's own values."""
    text = config.product().example()
    if get_output().json_mode:
        get_output().result({"example": text})
        return
    typer.echo(text)
