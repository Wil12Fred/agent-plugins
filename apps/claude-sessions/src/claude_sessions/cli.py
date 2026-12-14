"""``claude-sessions`` — find, drive and supervise Claude Code sessions.

Sessions are addressed by full id or a unique prefix. Anything that types into, stops or
starts a session is a write: it refuses without ``--confirm-prod-write`` and ``--dry-run``
rehearses it. Workers (named sessions kept alive to receive work) are not declared here: the
session manager reads them from its own configuration and starts them through this package's
plugin; ``new`` takes every argument a session is started with.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import NotFoundError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

from claude_sessions import archive as archiving
from claude_sessions import config, remotecontrol
from claude_sessions import sessions as claude
from claude_sessions.engine import ENGINE

app = typer.Typer(name="claude-sessions", help=__doc__, no_args_is_help=True)
remote_app = typer.Typer(
    name="remote-control",
    help="Which sessions are reachable from claude.ai/mobile.",
    no_args_is_help=True,
)
config_app = typer.Typer(name="config", help="This tool's configuration.", no_args_is_help=True)
app.add_typer(remote_app)
app.add_typer(config_app)

SidArgument = Annotated[str, typer.Argument(help="Session id or a unique prefix.")]
DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Rehearse: show what would run, change nothing.")
]
ConfirmOption = Annotated[
    bool, typer.Option("--confirm-prod-write", help="Actually perform the action.")
]
COLUMNS = ["short", "name", "status", "started", "title", "project"]


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    set_output(Output(json_mode=json_mode, quiet=quiet))


def _allowed(
    action: str, target: str, consequence: Consequence, *, dry_run: bool, confirm: bool
) -> bool:
    """The write gate. A rehearsal still answers with an envelope."""
    intent = WriteIntent(action=action, target=target, consequence=consequence)
    if check_write(intent, dry_run=dry_run, confirmed=confirm):
        return True
    get_output().result({"target": target, "would": intent.describe(), "dry_run": True})
    return False


def _resolve(sid: str) -> str:
    full = ENGINE.resolve(sid)
    if not full:
        raise NotFoundError(f"session not found: {sid!r}", detail="`claude-sessions list`")
    return full


def _finish(data: dict[str, Any], *, ok: bool, text: str) -> None:
    get_output().result(data, human=text, ok=ok, message=None if ok else text)
    if not ok:
        # The runner calls the app with standalone_mode=False, where typer.Exit(1) only
        # becomes a return value nobody reads (measured: exit 0). SystemExit gets through.
        raise SystemExit(1)


# --- sessions ---------------------------------------------------------------
@app.command("list")
def list_sessions(
    live: Annotated[bool, typer.Option("--live", help="Only sessions open somewhere.")] = False,
    all_projects: Annotated[
        bool, typer.Option("--all-projects/--this-project", help="Every project, or one.")
    ] = True,
    project: Annotated[Path | None, typer.Option("--project", help="For --this-project.")] = None,
    query: Annotated[str, typer.Option("--query", help="Filter by title / id / project.")] = "",
    limit: Annotated[int, typer.Option("--limit", help="Max closed sessions.")] = 10,
) -> None:
    """List sessions; a row with no pid is closed: resumable, not injectable."""
    rows = claude.list_sessions(
        project=project, all_projects=all_projects, limit=limit, include_closed=not live
    )
    terms = query.lower().split()

    def matches(row: dict[str, Any]) -> bool:
        text = " ".join(str(row.get(k, "")) for k in ("title", "name", "sid", "project"))
        return all(term in text.lower() for term in terms)

    get_output().table([r for r in rows if matches(r)], columns=COLUMNS, title="sessions")


@app.command("last")
def last(sid: SidArgument) -> None:
    """Print a session's last response. Reads a transcript; runs nothing."""
    full = _resolve(sid)
    text = claude.last_response(full)
    if not text:
        raise NotFoundError(f"session {full[:8]} has no assistant response yet")
    get_output().result({"sid": full, "response": text}, human=text)


@app.command("send")
def send(
    sid: SidArgument,
    instruction: Annotated[list[str], typer.Argument(help="The instruction to send.")],
    fork: Annotated[
        bool, typer.Option("--fork", help="Branch a new session id (safe when it is busy).")
    ] = False,
    wait: Annotated[
        float | None, typer.Option("--wait", help="Seconds to wait for a live answer.")
    ] = None,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Send an instruction and print the answer: typed in when live, resumed when closed."""
    text = " ".join(instruction).strip()
    if not text:
        raise ValidationError("empty instruction")
    full = _resolve(sid)
    action = f"run an instruction ({text[:60]!r})"
    if not _allowed(
        action, f"session {full}", Consequence.SESSION, dry_run=dry_run, confirm=confirm
    ):
        return
    code, answer = claude.dispatch(full, text, wait_timeout=wait, fork=fork)
    _finish({"sid": full, "response": answer}, ok=code == 0, text=answer)


def _live_action(sid: str, verb: str, done: str, *, dry_run: bool, confirm: bool) -> None:
    full = _resolve(sid)
    if not _allowed(
        verb, f"session {full}", Consequence.LOCAL_PROCESS, dry_run=dry_run, confirm=confirm
    ):
        return
    pid = claude.live_pid(full)
    if not pid:
        raise NotFoundError(f"session {full[:8]} is not running")
    act = ENGINE.interrupt if done == "stopped" else ENGINE.close
    ok, info = act(pid)
    _finish({"sid": full, done: ok, "result": info}, ok=ok, text=info)


@app.command("stop")
def stop(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Interrupt a live session's current generation (ESC in its terminal)."""
    _live_action(
        sid, "interrupt the current generation", "stopped", dry_run=dry_run, confirm=confirm
    )


@app.command("close")
def close(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Terminate a live session's process (SIGTERM, then SIGKILL)."""
    _live_action(sid, "terminate the session process", "closed", dry_run=dry_run, confirm=confirm)


@app.command("archive")
def archive(
    sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False
) -> None:
    """Take a closed session out of the listing. Its transcript stays; `unarchive` undoes it.

    Workers are not known here, so a worker's session is not refused: archive one through the
    session manager (its ``sessions archive``), which keeps the workers' records and refuses
    it, since the worker's next launch resumes that session.
    """
    full = _resolve(sid)
    if not _allowed(
        "archive", f"session {full}", Consequence.WORKSTATION, dry_run=dry_run, confirm=confirm
    ):
        return
    archiving.archive(full)
    get_output().result({"sid": full, "archived": True}, human=f"archived {full}")


@app.command("unarchive")
def unarchive(
    sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False
) -> None:
    """Bring an archived session back to the listing."""
    full = ENGINE.resolve(sid) or sid
    if not _allowed(
        "bring back", f"session {full}", Consequence.WORKSTATION, dry_run=dry_run, confirm=confirm
    ):
        return
    archiving.unarchive(full)
    get_output().result({"sid": full, "archived": False}, human=f"brought back {full}")


@app.command("delete")
def delete(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Delete a closed session for good: its transcript and its subagents'.

    As with ``archive``, a worker's session is not known to be one here.
    """
    full = _resolve(sid)
    if not _allowed(
        "delete for good",
        f"session {full}",
        Consequence.WORKSTATION,
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    archiving.delete(full)
    get_output().result({"sid": full, "deleted": True}, human=f"deleted {full}")


@app.command("new")
def new(
    prompt: Annotated[list[str] | None, typer.Argument(help="Optional opening prompt.")] = None,
    cwd: Annotated[Path | None, typer.Option("--cwd", help="Where it runs. Default: here.")] = None,
    name: Annotated[
        str, typer.Option("--name", help="Claude session name. Default: Claude's generated name.")
    ] = "",
    model: Annotated[str, typer.Option("--model", help="Default: the configured model.")] = "",
    via: Annotated[
        str,
        typer.Option(
            "--backend",
            help="claude-code, or gateway:<profile> (model-gateway; this session only).",
        ),
    ] = "",
    terminal: Annotated[
        str, typer.Option("--terminal", help="auto | tmux | vscode | konsole. Default: configured.")
    ] = "",
    permission_mode: Annotated[
        str, typer.Option("--permission-mode", help="Default: the configured mode.")
    ] = "",
    permission_prompts: Annotated[
        str, typer.Option("--permission-prompts", help="host | none. Default: Claude Code.")
    ] = "",
    headless: Annotated[
        bool, typer.Option("--headless", help="Run `claude -p`: one answer, no terminal.")
    ] = False,
    bare: Annotated[
        bool, typer.Option("--bare", help="Do not auto-discover CLAUDE.md or AGENTS.md.")
    ] = False,
    instructions_file: Annotated[
        Path | None,
        typer.Option(
            "--instructions-file",
            help="Explicit instructions file, passed as --append-system-prompt-file.",
        ),
    ] = None,
    mcp_config: Annotated[
        Path | None,
        typer.Option("--mcp-config", help="Explicit MCP config; only these MCP servers load."),
    ] = None,
    settings: Annotated[
        Path | None, typer.Option("--settings", help="Explicit Claude settings JSON file.")
    ] = None,
    setting_sources: Annotated[
        str,
        typer.Option(
            "--setting-sources",
            help="Comma-separated settings sources: user, project, local.",
        ),
    ] = "",
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Start a session, in a real terminal unless ``--headless``."""
    text = " ".join(prompt or []).strip()
    if headless and not text:
        raise ValidationError("empty prompt")
    where = (cwd or Path.cwd()).expanduser().resolve()
    if not where.is_dir():
        raise ValidationError(f"--cwd {where} is not a directory")
    for option, path in (
        ("--instructions-file", instructions_file),
        ("--mcp-config", mcp_config),
        ("--settings", settings),
    ):
        if path is not None:
            path = path.expanduser().resolve()
            if not path.is_file():
                raise ValidationError(f"{option} {path} is not a file")
            if option == "--instructions-file":
                instructions_file = path
            elif option == "--mcp-config":
                mcp_config = path
            else:
                settings = path
    if setting_sources:
        sources = [source.strip() for source in setting_sources.split(",") if source.strip()]
        invalid = [source for source in sources if source not in {"user", "project", "local"}]
        if not sources or invalid:
            raise ValidationError("--setting-sources must contain only: user, project, local")
        setting_sources = ",".join(dict.fromkeys(sources))
    if permission_prompts not in {"", "host", "none"}:
        raise ValidationError("--permission-prompts must be host or none")
    kind = "headless" if headless else "terminal"
    if not _allowed(
        f"start a {kind} session",
        str(where),
        Consequence.LOCAL_PROCESS,
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    if headless:
        sid, answer = claude.create_headless(
            text,
            where,
            model,
            name=name,
            mode=permission_mode,
            permission_prompts=permission_prompts,
            bare=bare,
            instructions_file=instructions_file,
            mcp_config=mcp_config,
            settings=settings,
            setting_sources=setting_sources,
            via=via,
        )
        _finish({"sid": sid, "response": answer}, ok=bool(sid), text=f"{sid or ''}\n{answer}")
        return
    target = terminal or config.get("terminal")
    sid, info = claude.open_terminal_session(
        text,
        where,
        model=model,
        terminal=target,
        mode=permission_mode,
        permission_prompts=permission_prompts,
        name=name,
        bare=bare,
        instructions_file=instructions_file,
        mcp_config=mcp_config,
        settings=settings,
        setting_sources=setting_sources,
        via=via,
    )
    _finish({"sid": sid, "where": info}, ok=bool(sid), text=f"{sid or ''} {info}")


@app.command("health")
def health() -> None:
    """Does Claude Code answer, what is missing on this machine, how many live sessions."""
    get_output().result(
        {
            "claude_ok": ENGINE.healthy(),
            "live_sessions": len([a for a in claude.agents() if a.get("pid")]),
            "requirements": ENGINE.requirements(),
        }
    )


# --- remote control ---------------------------------------------------------
@remote_app.command("check")
def remote_control_check(
    session: Annotated[
        list[str] | None,
        typer.Option("--session", help="Session name (repeatable)."),
    ] = None,
    every: Annotated[
        bool,
        typer.Option(
            "--all",
            help="Every live session instead of names. Background sessions are listed but "
            "cannot have Remote Control, so they never fail the check.",
        ),
    ] = False,
) -> None:
    """Is each session connected to Remote Control? Exits 1 when one that can be is not."""
    live = remotecontrol.live_sessions()
    if every:
        rows = remotecontrol.status_all(live)
    else:
        if not session:
            raise ValidationError("name the sessions with --session, or pass --all")
        names = list(dict.fromkeys(session))
        rows = remotecontrol.status(names, live)
    ok = remotecontrol.all_ok(rows)
    _finish({"sessions": rows, "ok": ok}, ok=ok, text="\n".join(str(r) for r in rows))


# --- configuration ----------------------------------------------------------
@config_app.command("show")
def config_show() -> None:
    """Every setting with its value and where it came from."""
    found = config.load()
    for warning in found.warnings:
        get_output().warn(warning)
    rows = found.show()
    out = get_output()
    if out.json_mode:
        out.result(
            {
                "file": str(found.file) if found.file else None,
                "settings": rows,
                "warnings": list(found.warnings),
            }
        )
        return
    shown = [
        {**r, "deprecated": f"deprecated: {r['deprecated']}" if "deprecated" in r else ""}
        for r in rows
    ]
    out.table(shown, columns=["key", "value", "source", "deprecated"], title=str(found.file or ""))


@config_app.command("example")
def config_example() -> None:
    """Print a commented config.toml."""
    text = config.example()
    if get_output().json_mode:
        get_output().result({"example": text})
        return
    typer.echo(text, nl=False)  # verbatim: Rich would read a [[table]] as markup


@app.command("scratch-clean")
def scratch_clean(
    path: Annotated[str, typer.Argument(help="One file or folder inside your scratchpad.")],
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Delete from the calling session's own scratchpad; passing the scratchpad empties it."""
    from claude_sessions import scratch

    chosen = scratch.plan(path, scratch.scratchpad())
    intent = WriteIntent(
        consequence=Consequence.WORKSTATION,
        action=f"delete {len(chosen.targets)} path(s)",
        target=path,
    )
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        get_output().result(chosen.as_dict() | {"dry_run": True, "deleted": [], "failed": []})
        return
    deleted, failed = scratch.apply(chosen)
    get_output().result(chosen.as_dict() | {"dry_run": False, "deleted": deleted, "failed": failed})
    if failed:
        raise typer.Exit(1)


def main() -> None:
    """Console-script entry point."""
    from opscore.cli import run

    run(app)
