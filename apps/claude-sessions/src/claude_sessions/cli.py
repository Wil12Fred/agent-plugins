"""``claude-sessions`` — find, drive and supervise Claude Code sessions.

Sessions are addressed by full id or a unique prefix. Anything that types into, stops or
starts a session is a write: it refuses without ``--confirm-prod-write`` and ``--dry-run``
rehearses it. Workers come from the ``[[worker]]`` tables of this tool's own config file.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import typer
from opscore.errors import ConfigError, GuardError, NotFoundError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

from claude_sessions import config, remotecontrol
from claude_sessions import sessions as claude
from claude_sessions.engine import ENGINE
from claude_sessions.runtime import RUNTIME, Outcome
from claude_sessions.workerspec import ClaudeWorker
from claude_sessions.workerstate import WorkerState, locked

app = typer.Typer(name="claude-sessions", help=__doc__, no_args_is_help=True)
worker_app = typer.Typer(
    name="worker", help="Named sessions kept alive to receive work.", no_args_is_help=True
)
remote_app = typer.Typer(
    name="remote-control",
    help="Which sessions are reachable from claude.ai/mobile.",
    no_args_is_help=True,
)
config_app = typer.Typer(name="config", help="This tool's configuration.", no_args_is_help=True)
app.add_typer(worker_app)
app.add_typer(remote_app)
app.add_typer(config_app)

SidArgument = Annotated[str, typer.Argument(help="Session id or a unique prefix.")]
DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Rehearse: show what would run, change nothing.")
]
ConfirmOption = Annotated[
    bool, typer.Option("--confirm-prod-write", help="Actually perform the action.")
]
NameOption = Annotated[
    str | None, typer.Option("--name", help="Worker session name. Default: every worker.")
]
OneNameOption = Annotated[
    str | None, typer.Option("--name", help="Worker session name. Default: the only worker.")
]
COLUMNS = ["short", "name", "status", "started", "title", "project"]
BUSY_POLL = 2.0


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
    """Compress a closed session's transcript and take it out of the listing."""
    full = _resolve(sid)
    for name, record in WorkerState(config.get("workers_state")).records().items():
        if RUNTIME.owns(record, full):
            raise GuardError(
                f"session {full[:8]} is the session of worker {name!r}",
                detail="its next launch resumes it",
            )
    if not _allowed(
        "archive", f"session {full}", Consequence.WORKSTATION, dry_run=dry_run, confirm=confirm
    ):
        return
    text = claude.archive_session(full)
    # The library reports in text; the transcript being gone is what "archived" means.
    ok = claude.find_session(full) is None and full in claude.archived_sessions()
    _finish({"sid": full, "archived": ok, "result": text}, ok=ok, text=text)


@app.command("new")
def new(
    prompt: Annotated[list[str] | None, typer.Argument(help="Optional opening prompt.")] = None,
    cwd: Annotated[Path | None, typer.Option("--cwd", help="Where it runs. Default: here.")] = None,
    name: Annotated[
        str, typer.Option("--name", help="Claude session name. Default: Claude's generated name.")
    ] = "",
    model: Annotated[str, typer.Option("--model", help="Default: the configured model.")] = "",
    terminal: Annotated[
        str, typer.Option("--terminal", help="auto | tmux | vscode | konsole. Default: configured.")
    ] = "",
    permission_mode: Annotated[
        str, typer.Option("--permission-mode", help="Default: the configured mode.")
    ] = "",
    permission_prompts: Annotated[
        str,
        typer.Option("--permission-prompts", help="host | none. Default: Claude Code.")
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
            raise ValidationError(
                "--setting-sources must contain only: user, project, local"
            )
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
        typer.Option("--session", help="Session name (repeatable). Default: every worker."),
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
        names = list(dict.fromkeys(session or [w.session for w in _workers()]))
        rows = remotecontrol.status(names, live)
    ok = remotecontrol.all_ok(rows)
    _finish({"sessions": rows, "ok": ok}, ok=ok, text="\n".join(str(r) for r in rows))


# --- workers ----------------------------------------------------------------
def _workers() -> list[ClaudeWorker]:
    """The workers of the config file; refuses none, a duplicate, or an invalid one."""
    data, target = config.product().read()
    raw = data.get("worker", [])
    if not isinstance(raw, list) or not all(isinstance(r, dict) for r in raw):
        raise ConfigError(f"config file {target}: each [[worker]] must be a table")
    if not raw:
        raise ConfigError(
            "no [[worker]] is configured" + (f" in {target}" if target else ""),
            detail="`claude-sessions config example` prints one; it goes in "
            "$XDG_CONFIG_HOME/claude-sessions/config.toml or the file CLAUDE_SESSIONS_CONFIG names",
        )
    found: list[ClaudeWorker] = []
    for index, table in enumerate(raw):
        name = table.get("session")
        label = repr(name.strip()) if isinstance(name, str) and name.strip() else f"#{index + 1}"
        where = f"config file {target}: worker {label}"
        spec, warnings = RUNTIME.parse(table, where)
        for warning in warnings:
            get_output().warn(warning)
        if any(w.session == spec.session for w in found):
            raise ConfigError(f"{where}: key 'session' is duplicated")
        found.append(spec)
    return found


def _select(name: str | None) -> list[ClaudeWorker]:
    specs = _workers()
    chosen = [s for s in specs if name is None or s.session == name]
    if not chosen:
        known = ", ".join(s.session for s in specs)
        raise NotFoundError(f"no worker {name!r}; configured: {known}")
    return chosen


def _one(name: str | None) -> ClaudeWorker:
    chosen = _select(name)
    if len(chosen) != 1:
        raise ValidationError(f"pass --name: {', '.join(s.session for s in chosen)}")
    return chosen[0]


def _row(spec: ClaudeWorker, outcome: Outcome) -> dict[str, Any]:
    shown = {k: v for k, v in asdict(outcome).items() if v not in ("", None, (), False)}
    return {"session": spec.session, "ok": outcome.ok, **shown}


def _human(rows: Iterable[dict[str, Any]]) -> str:
    return "\n".join(
        f"{r['session']}: {r['action']} — {r.get('reason', '')} {r.get('advice', '')}".rstrip()
        for r in rows
    )


@worker_app.command("status")
def worker_status(name: NameOption = None) -> None:
    """What the next delivery to each worker would do. Changes nothing; exits 1 on a problem."""
    specs = _select(name)
    state = WorkerState(config.get("workers_state"))
    rows = []
    for spec in specs:
        record = state.record(spec.session)
        row = _row(spec, RUNTIME.inspect(spec, record))
        rows.append({**row, "recorded": record, "spec": RUNTIME.summary(spec)})
    ok = all(r["ok"] for r in rows)
    _finish({"workers": rows}, ok=ok, text=_human(rows))


@worker_app.command("ensure")
def worker_ensure(
    name: NameOption = None, dry_run: DryRunOption = False, confirm: ConfirmOption = False
) -> None:
    """Start every tmux worker that is not running, resuming its recorded session."""
    specs = _select(name)
    target = ", ".join(s.session for s in specs)
    if not _allowed(
        "start missing workers", target, Consequence.LOCAL_PROCESS, dry_run=dry_run, confirm=confirm
    ):
        return
    rows = []
    with locked(config.get("workers_state")) as state:
        for spec in specs:
            record, recent = state.record(spec.session), state.recent(spec.session)
            outcome = RUNTIME.ensure(spec, record, recent=recent)
            state.store(spec.session, outcome)
            rows.append(_row(spec, outcome))
    _finish({"workers": rows}, ok=all(r["ok"] for r in rows), text=_human(rows))


@worker_app.command("send")
def worker_send(
    prompt: Annotated[list[str], typer.Argument(help="The prompt to hand over.")],
    name: OneNameOption = None,
    wait: Annotated[
        float, typer.Option("--wait", help="Seconds to keep offering it while it is busy.")
    ] = 0.0,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Hand a prompt to a worker, starting or relaunching it if needed.

    Exits 1 when it was not delivered. There is no queue here: a busy worker's prompt is
    offered again until ``--wait`` runs out, and then it is the caller's again.
    """
    text = " ".join(prompt).strip()
    if not text:
        raise ValidationError("empty prompt")
    spec = _one(name)
    if not _allowed(
        f"hand over a prompt ({text[:60]!r})",
        f"worker {spec.session}",
        Consequence.SESSION,
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    deadline = time.monotonic() + wait
    while True:
        with locked(config.get("workers_state")) as state:
            record, recent = state.record(spec.session), state.recent(spec.session)
            outcome = RUNTIME.deliver(spec, record, text, recent=recent)
            state.store(spec.session, outcome)
        if outcome.action != "busy" or time.monotonic() >= deadline:
            break
        time.sleep(BUSY_POLL)
    for warning in outcome.warnings:
        get_output().warn(warning)
    row = {**_row(spec, outcome), "delivered": outcome.delivered}
    _finish(row, ok=outcome.delivered, text=_human([row]))


@worker_app.command("restart")
def worker_restart(
    name: OneNameOption = None,
    wait: Annotated[float, typer.Option("--wait", help="Seconds to wait for it to be idle.")] = 0.0,
    fresh: Annotated[
        bool, typer.Option("--fresh", help="Start an empty conversation instead of resuming.")
    ] = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Restart a tmux worker on its recorded session (new permissions need a restart).

    Refuses while it is mid-turn or a subagent runs, unless ``--wait`` lets it finish.
    """
    spec = _one(name)
    if not _allowed(
        "restart",
        f"worker {spec.session}",
        Consequence.LOCAL_PROCESS,
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    with locked(config.get("workers_state")) as state:
        outcome = RUNTIME.restart(spec, state.record(spec.session), wait=wait, fresh=fresh)
        state.store(spec.session, outcome)
    row = _row(spec, outcome)
    _finish(row, ok=outcome.ok, text=_human([row]))


@worker_app.command("doctor")
def worker_doctor(name: NameOption = None) -> None:
    """Is a tmux worker linked to another Claude session? Read-only; exits 1 when tainted."""
    report = RUNTIME.doctor(_select(name))
    get_output().result(
        report, ok=bool(report["ok"]), message=None if report["ok"] else "a worker is tainted"
    )
    if not report["ok"]:
        raise SystemExit(1)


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
    typer.echo(text, nl=False)  # verbatim: Rich would read [[worker]] as markup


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
