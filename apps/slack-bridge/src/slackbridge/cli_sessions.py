"""``slack-bridge sessions``: the sessions of every installed engine."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from agent_sessions.ports import Engine
from agent_sessions.sessions import Sessions
from opscore.errors import ConfigError, NotFoundError, ValidationError
from opscore.guard import Consequence
from opscore.output import get_output

from slackbridge import cli_common
from slackbridge.cli_common import (
    AppOption,
    ChannelOption,
    ConfirmOption,
    DryRunOption,
    SidArgument,
    permitted,
)

app = typer.Typer(
    name="sessions", help="Agent sessions: list, read, dispatch, close.", no_args_is_help=True
)
COLUMNS = ["engine", "short", "status", "started", "title", "project"]


def _default_engine(found: Sessions) -> Engine:
    engine = found.default_engine()
    if engine is None:
        raise ConfigError(
            "no agent engine is installed, so no session can be started",
            detail="install a package with an `agent_sessions.engines` plugin; "
            "see `agent-sessions plugins`",
        )
    return engine


@app.command("list")
def list_sessions(
    engine: Annotated[str, typer.Option("--engine", help="An installed engine, or all.")] = "all",
    live: Annotated[bool, typer.Option("--live", help="Only open in a terminal.")] = False,
    all_projects: Annotated[
        bool, typer.Option("--all-projects/--this-project", help="Every project, or just this one.")
    ] = True,
    project: Annotated[
        Path | None, typer.Option("--project", help="Project directory for --this-project.")
    ] = None,
    query: Annotated[str, typer.Option("--query", help="Filter by title / id / project.")] = "",
    limit: Annotated[int, typer.Option("--limit", help="Max sessions per engine.")] = 10,
) -> None:
    """List sessions with their opening prompt as the title. A row with no pid is closed."""
    found = cli_common.sessions()
    known = ["all", *(e.key for e in found.engines())]
    if engine not in known:
        raise ValidationError(f"unknown engine {engine!r}; expected one of {', '.join(known)}")
    rows = found.list_all(
        project=project,
        all_projects=all_projects,
        live_only=live,
        engine=engine,
        limit=limit,
        query=query,
    )
    get_output().table(rows, columns=COLUMNS, title="sessions")


@app.command("last")
def last(sid: SidArgument) -> None:
    """Print a session's last assistant response. Reads a transcript; runs nothing."""
    found = cli_common.sessions()
    owned = found.owner(sid)
    if not owned:
        raise NotFoundError(found.lookup_error(sid) or f"session not found: {sid!r}")
    engine, full = owned
    text = engine.last_response(full)
    if not text:
        raise NotFoundError(f"session {full[:8]} has no assistant response yet")
    get_output().result({"engine": engine.key, "sid": full, "response": text}, human=text)


@app.command("send")
def send(
    sid: SidArgument,
    instruction: Annotated[list[str], typer.Argument(help="The instruction to send.")],
    fork: Annotated[
        bool, typer.Option("--fork", help="Branch a new session id (safe when the target is busy).")
    ] = False,
    wait: Annotated[
        int | None, typer.Option("--wait", help="Seconds to wait for a live session's new answer.")
    ] = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Send an instruction to a session and print its answer.

    A live session is typed into; a closed one is resumed from its own project directory.
    """
    text = " ".join(instruction).strip()
    if not text:
        raise ValidationError("empty instruction")
    if not permitted(
        Consequence.EXTERNAL,
        f"run an agent instruction ({text[:60]!r})",
        f"session {sid}",
        {"sid": sid, "instruction": text, "dry_run": True},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    out = cli_common.sessions().dispatch(f"{sid} {text}", wait=wait, fork=fork)
    get_output().result({"sid": sid, "response": out}, human=out)


@app.command("stop")
def stop(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Interrupt a live session's current generation by sending ESC to its terminal."""
    if permitted(
        # A session runs on this machine; nobody outside it sees the ESC.
        Consequence.LOCAL_PROCESS,
        "interrupt the current generation",
        f"session {sid}",
        {"sid": sid, "stopped": False},
        dry_run=dry_run,
        confirm=confirm,
        say=True,
    ):
        out = cli_common.sessions().stop(sid)
        get_output().result({"sid": sid, "result": out}, human=out)


@app.command("close")
def close(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Terminate a live session's process (SIGTERM, then SIGKILL). The terminal tab stays."""
    if permitted(
        Consequence.LOCAL_PROCESS,
        "terminate the session process",
        f"session {sid}",
        {"sid": sid, "closed": False},
        dry_run=dry_run,
        confirm=confirm,
        say=True,
    ):
        out = cli_common.sessions().close(sid)
        get_output().result({"sid": sid, "result": out}, human=out)


@app.command("new")
def new(
    prompt: Annotated[list[str], typer.Argument(help="Opening prompt for the session.")],
    model: Annotated[str, typer.Option("--model", help="A model of the default engine.")] = "",
    headless: Annotated[
        bool,
        typer.Option("--headless", help="One answer, without opening a terminal."),
    ] = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Start a new session of the default engine.

    In a real terminal, so it can be given follow-up instructions; ``--headless`` answers once
    and can only be resumed later by id.
    """
    text = " ".join(prompt).strip()
    if not text:
        raise ValidationError("empty prompt")
    found = cli_common.sessions()
    engine = _default_engine(found)
    if not permitted(
        Consequence.LOCAL_PROCESS,
        f"start a {'headless' if headless else 'terminal'} {engine.key.capitalize()} session",
        str(found.settings.new_session_cwd),
        {"prompt": text, "started": False},
        dry_run=dry_run,
        confirm=confirm,
        say=True,
    ):
        return
    if headless:
        sid, answer = found.start_headless(engine, text, model=model)
        get_output().result({"sid": sid, "response": answer}, human=f"{sid}\n\n{answer}")
        return
    sid, where, _ = found.start(engine, text, model=model)
    if not sid:
        raise ValidationError(where)
    get_output().result({"sid": sid, "where": where}, human=f"{sid} → {where}")


@app.command("notify")
def notify(
    channel: ChannelOption = None,
    live: Annotated[bool, typer.Option("--live", help="Only terminal-open sessions.")] = False,
    app: AppOption = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Post the current session listing to Slack (the mobile-friendly one-line-per-session form).

    Any reply in the resulting thread becomes an instruction for that session.
    """
    found = cli_common.sessions()
    slack = cli_common.chosen(app)
    target = cli_common.require_channel(found.settings, channel, slack)
    rows = found.list_all(all_projects=True, live_only=live, limit=25)
    body = (
        "\n\n".join(
            f"{'🟠' if r['status'] == 'busy' else '⚪'} *{r['status']}* `{r['short']}` · "
            f"{r['started']}\n{r['title']}"
            for r in rows
        )
        or "(sin sesiones)"
    )
    if not permitted(
        Consequence.EXTERNAL,
        f"post {len(rows)} session rows to Slack",
        target,
        {"channel": target, "rows": len(rows), "preview": body},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    who = cli_common.mention(found.settings, slack)
    ts = slack.api.post(target, f"{who}*Sesiones*\n{body}")
    get_output().result({"channel": target, "ts": ts, "rows": len(rows)})
