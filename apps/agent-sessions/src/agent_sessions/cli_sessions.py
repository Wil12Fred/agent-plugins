"""``agent-sessions sessions``: the sessions of every installed engine."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import NotFoundError, ValidationError
from opscore.guard import Consequence
from opscore.output import get_output

from agent_sessions import cli_common, core
from agent_sessions import settings as settings_mod
from agent_sessions.cli_common import ConfirmOption, DryRunOption, permitted
from agent_sessions.ports import Engine
from agent_sessions.sessions import Sessions

app = cli_common.group("sessions", "Sessions: list, read, send, stop, close, archive, open.")

COLUMNS = ["engine", "short", "status", "started", "model", "context", "title", "project"]
SidArgument = Annotated[str, typer.Argument(help="Full session id or a unique prefix.")]


def _context(row: dict[str, Any]) -> str:
    """``2.3k / 65.5k``: what the model holds, and the most it can when its engine says."""
    parts = [row.get("context_tokens"), row.get("context_window")]
    if not parts[0]:
        return ""
    return " / ".join(f"{n / 1000:.1f}k" if n else "?" for n in parts)


def _sessions() -> Sessions:
    return core.sessions_only(settings_mod.load(), cli_common.current())


def _engine(found: Sessions, key: str) -> Engine:
    known = [e.key for e in found.engines()]
    for engine in found.engines():
        if engine.key == key:
            return engine
    raise ValidationError(f"unknown engine {key!r}; installed: {', '.join(known) or 'none'}")


@app.command("list")
def list_(
    engine: Annotated[str, typer.Option("--engine", help="An installed engine, or all.")] = "all",
    live: Annotated[bool, typer.Option("--live", help="Only open in a terminal.")] = False,
    all_projects: Annotated[
        bool, typer.Option("--all-projects/--this-project", help="Every project, or this one.")
    ] = True,
    project: Annotated[
        Path | None, typer.Option("--project", help="Directory for --this-project.")
    ] = None,
    query: Annotated[str, typer.Option("--query", help="Filter by title / id / project.")] = "",
    limit: Annotated[int, typer.Option("--limit", help="Max sessions per engine.")] = 10,
) -> None:
    """List sessions with their opening prompt as the title."""
    found = _sessions()
    if engine != "all":
        _engine(found, engine)
    rows = found.list_all(
        project=project,
        all_projects=all_projects,
        live_only=live,
        engine=engine,
        limit=limit,
        query=query,
    )
    if not get_output().json_mode:
        rows = [{**r, "context": _context(r)} for r in rows]
    get_output().table(rows, columns=COLUMNS, title="sessions")


@app.command("last")
def last(sid: SidArgument) -> None:
    """Print a session's last response. Reads a transcript; runs nothing."""
    owned = _sessions().owner(sid)
    if not owned:
        raise NotFoundError(f"session not found: {sid!r}")
    engine, full = owned
    text = engine.last_response(full)
    if not text:
        raise NotFoundError(f"session {full[:8]} has no assistant response yet")
    get_output().result({"engine": engine.key, "sid": full, "response": text}, human=text)


@app.command("history")
def history(
    sid: SidArgument,
    limit: Annotated[int, typer.Option("--limit", help="The last N messages; 0: all.")] = 0,
) -> None:
    """Print what was said in a session, oldest first. Reads a transcript; runs nothing."""
    found = _sessions()
    owned = found.owner(sid)
    if not owned:
        raise NotFoundError(f"session not found: {sid!r}")
    engine, full = owned
    said = found.history(full)
    if said is None:
        raise ValidationError(f"{engine.label} cannot say what was said in a session")
    said = said[-limit:] if limit > 0 else said
    human = "\n\n".join(f"[{m['role']}] {m.get('at', '')}\n{m['content']}" for m in said)
    get_output().result({"engine": engine.key, "sid": full, "messages": said}, human=human)


@app.command("send")
def send(
    sid: SidArgument,
    instruction: Annotated[list[str], typer.Argument(help="The instruction to send.")],
    fork: Annotated[
        bool, typer.Option("--fork", help="Branch a new session id (safe when it is busy).")
    ] = False,
    wait: Annotated[
        int | None, typer.Option("--wait", help="Seconds to wait for the new answer.")
    ] = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Send an instruction to a session and print its answer."""
    text = " ".join(instruction).strip()
    if not text:
        raise ValidationError("empty instruction")
    if not permitted(
        Consequence.EXTERNAL,
        f"run an agent instruction ({text[:60]!r})",
        f"session {sid}",
        {"sid": sid, "instruction": text},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    out = _sessions().dispatch(f"{sid} {text}", wait=wait, fork=fork)
    get_output().result({"sid": sid, "response": out}, human=out)


@app.command("stop")
def stop(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Interrupt a live session's current generation."""
    if permitted(
        Consequence.LOCAL_PROCESS,
        "interrupt the current generation",
        f"session {sid}",
        {"sid": sid, "stopped": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        out = _sessions().stop(sid)
        get_output().result({"sid": sid, "result": out}, human=out)


@app.command("close")
def close(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Terminate a live session's process. Its terminal stays."""
    if permitted(
        Consequence.LOCAL_PROCESS,
        "terminate the session process",
        f"session {sid}",
        {"sid": sid, "closed": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        out = _sessions().close(sid)
        get_output().result({"sid": sid, "result": out}, human=out)


@app.command("archive")
def archive(
    sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False
) -> None:
    """Hide an inactive session from listings; a worker's own session is refused."""
    if permitted(
        Consequence.WORKSTATION,
        "archive the session",
        f"session {sid}",
        {"sid": sid, "archived": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        out = _sessions().archive(sid)
        get_output().result({"sid": sid, "result": out}, human=out)


@app.command("open")
def open_(
    sid: SidArgument,
    terminal: Annotated[str, typer.Option("--terminal", help="Where; default: the engine's.")] = "",
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Open a saved session in a terminal, on the model it ran on."""
    if not permitted(
        Consequence.LOCAL_PROCESS,
        "open the session",
        f"session {sid}",
        {"sid": sid, "opened": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    opened, where = _sessions().open(sid, terminal)
    if not opened:
        raise ValidationError(where)
    get_output().result({"sid": opened, "where": where}, human=where)


@app.command("new")
def new(
    prompt: Annotated[list[str], typer.Argument(help="Opening prompt for the session.")],
    engine: Annotated[str, typer.Option("--engine", help="Default: by its first word.")] = "",
    model: Annotated[str, typer.Option("--model", help="A model of that engine.")] = "",
    terminal: Annotated[str, typer.Option("--terminal", help="Where to open it.")] = "",
    cwd: Annotated[Path | None, typer.Option("--cwd", help="Where it runs.")] = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Open a new session; its first word chooses the engine unless ``--engine`` does."""
    text, found = " ".join(prompt).strip(), _sessions()
    if not text:
        raise ValidationError("empty prompt")
    chosen = (_engine(found, engine), text) if engine else found.for_prompt(text)
    if chosen is None:
        raise NotFoundError(
            "no engine is installed", detail="`agent-sessions plugins` lists what is"
        )
    where_to = str(cwd or found.settings.new_session_cwd)
    if not permitted(
        Consequence.LOCAL_PROCESS,
        f"start a {chosen[0].key} session",
        where_to,
        {"prompt": chosen[1], "started": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    sid, where, answer = found.start(*chosen, model=model, terminal=terminal, cwd=cwd)
    if not sid:
        raise ValidationError(answer or where)
    human = f"{sid} → {where}" + (f"\n\n{answer}" if answer else "")
    data = {"engine": chosen[0].key, "sid": sid, "where": where, "response": answer}
    get_output().result(data, human=human)
