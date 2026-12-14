"""``codex-sessions`` — find, drive and archive Codex sessions."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import terminals
import typer
from opscore.errors import (
    BridgeError,
    ConfigError,
    GuardError,
    NotFoundError,
    UpstreamTimeoutError,
    ValidationError,
)
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

from codex_sessions import config, drive, listing, processes, saved, transcripts
from codex_sessions.engine import ENGINE
from codex_sessions.transcripts import CodexSession

app = typer.Typer(
    name="codex-sessions",
    help="Find, drive and archive Codex sessions.",
    no_args_is_help=True,
)
config_app = typer.Typer(help="What is configured, and from where.", no_args_is_help=True)
app.add_typer(config_app, name="config")

Sid = Annotated[str, typer.Argument(help="A session id, or the start of one.")]
DryRun = Annotated[bool, typer.Option("--dry-run", help="Say what would happen; do nothing.")]
Confirm = Annotated[bool, typer.Option("--confirm-prod-write", help="Really do it.")]
Language = Annotated[str | None, typer.Option("--reply-language", help="Ask for this language.")]
Suffix = Annotated[
    str | None, typer.Option("--reply-suffix", help="Text added to the instruction.")
]


@app.callback()
def _root(
    ctx: typer.Context,
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
    binary: Annotated[str | None, typer.Option("--binary", help="The codex program.")] = None,
    home: Annotated[str | None, typer.Option("--home", help="Codex's home directory.")] = None,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))
    ctx.obj = {"binary": binary, "home": home}
    _configure(ctx.obj)


def _configure(options: dict[str, Any]) -> None:
    """Resolve once per invocation, warning once, with the command line on top."""
    loaded: list[config.Settings] = []

    def provide() -> config.Settings:
        if not loaded:
            found = config.resolve(options=options)
            for warning in found.warnings:
                get_output().warn(warning)
            loaded.append(config.settings(found))
        return loaded[0]

    config.use(provide)


def _say(data: dict[str, Any], text: str) -> None:
    """Text as it is: an answer holds brackets, which a rich renderer reads as markup."""
    out = get_output()
    if out.json_mode:
        out.result(data)
    else:
        typer.echo(text)


def _answer(code: int, text: str) -> None:
    if code == drive.UNFINISHED:
        raise UpstreamTimeoutError(text)
    if code:
        raise BridgeError(text)


def _client(session: CodexSession) -> int:
    pid = processes.live_pid(session)
    if not pid:
        raise NotFoundError(
            f"session {session.sid[:8]} is not open in any terminal that can be told apart",
            detail="two clients started together in one directory are left alone on purpose",
        )
    return pid


@app.command("list")
def list_(
    project: Annotated[
        Path | None, typer.Option("--project", help="Directory; the current one by default.")
    ] = None,
    all_projects: Annotated[bool, typer.Option("--all", help="Every directory.")] = False,
    limit: Annotated[int, typer.Option("--limit", min=1, help="At most this many.")] = 10,
) -> None:
    """Sessions of a directory, newest first."""
    rows = listing.list_sessions(project=project, all_projects=all_projects, limit=limit)
    columns = ["short", "status", "started", "pid", "name", "title", "project"]
    get_output().table(rows, columns=columns)


@app.command()
def last(sid: Sid) -> None:
    """The last answer of a session. Runs nothing."""
    session = transcripts.find_session(sid)
    if not session.last_response:
        raise NotFoundError(f"session {session.sid[:8]} has no answer yet")
    _say({"sid": session.sid, "answer": session.last_response}, session.last_response)


@app.command()
def send(
    ctx: typer.Context,
    sid: Sid,
    instruction: Annotated[str, typer.Argument(help="What to ask it.")],
    wait: Annotated[
        float | None, typer.Option("--wait", help="Seconds to wait for an open session.")
    ] = None,
    timeout: Annotated[
        float | None, typer.Option("--timeout", help="Seconds a closed one may take.")
    ] = None,
    reply_language: Language = None,
    reply_suffix: Suffix = None,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Ask a session something: typed into its terminal if open, resumed if not."""
    if not instruction.strip():
        raise ValidationError("nothing to send; use `last` for the last answer")
    given = {"reply_language": reply_language, "reply_suffix": reply_suffix}
    _configure({**ctx.obj, **given, "wait": wait, "timeout": timeout})
    session = transcripts.find_session(sid)
    prompt = instruction.strip() + config.current().directive
    pid = processes.live_pid(session)
    if pid:
        ok, route = drive.send_live(pid, prompt, dry_run=True)
        if not ok:
            raise NotFoundError(route)
    else:
        route = drive.resume(session, prompt, dry_run=True)[1]
    intent = WriteIntent(f"send to session {session.sid[:8]}", route, Consequence.SESSION)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _say({"sid": session.sid, "dry_run": True, "route": route}, route)
        return
    code, text = drive.dispatch(session.sid, prompt)
    _answer(code, text)
    _say({"sid": session.sid, "dry_run": False, "answer": text}, text)


@app.command()
def stop(sid: Sid, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Press ESC in the terminal of an open session."""
    session = transcripts.find_session(sid)
    pid = _client(session)
    intent = WriteIntent(f"interrupt session {session.sid[:8]}", f"pid {pid}", Consequence.SESSION)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _say({"sid": session.sid, "pid": pid, "dry_run": True}, f"would interrupt pid {pid}")
        return
    ok, info = terminals.interrupt(pid)
    if not ok:
        raise BridgeError(info)
    _say({"sid": session.sid, "pid": pid, "dry_run": False, "route": info}, info)


@app.command()
def close(sid: Sid, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """End the client of an open session. Its transcript and terminal stay."""
    session = transcripts.find_session(sid)
    pid = _client(session)
    intent = WriteIntent(
        f"end the client of session {session.sid[:8]}", f"pid {pid}", Consequence.LOCAL_PROCESS
    )
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _say({"sid": session.sid, "pid": pid, "dry_run": True}, f"would end pid {pid}")
        return
    ok, info = terminals.terminate(pid)
    if not ok:
        raise BridgeError(info)
    _say({"sid": session.sid, "pid": pid, "dry_run": False, "result": info}, info)


@app.command()
def archive(sid: Sid, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Put a closed session out of the way (`codex archive`). `unarchive` brings it back."""
    session = transcripts.find_session(sid)
    if processes.live_pid(session):
        raise GuardError(
            f"session {session.sid[:8]} is open, so it is not archived", detail="close it first"
        )
    intent = WriteIntent("archive", f"session {session.sid[:8]}", Consequence.WORKSTATION)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _say({"sid": session.sid, "dry_run": True}, f"would archive {session.sid}")
        return
    saved.archive(session.sid)
    _say({"sid": session.sid, "dry_run": False, "archived": True}, f"archived {session.sid}")


@app.command()
def unarchive(sid: Sid, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Bring an archived session back to the listings (`codex unarchive`)."""
    full = saved.find_archived(sid)
    intent = WriteIntent("bring back", f"session {full[:8]}", Consequence.WORKSTATION)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _say({"sid": full, "dry_run": True}, f"would bring back {full}")
        return
    saved.unarchive(full)
    _say({"sid": full, "dry_run": False, "archived": False}, f"brought back {full}")


@app.command()
def delete(sid: Sid, dry_run: DryRun = False, confirm: Confirm = False) -> None:
    """Delete a closed session for good, its transcript included (`codex delete`)."""
    try:
        session = transcripts.find_session(sid)
        full, pid = session.sid, processes.live_pid(session)
    except NotFoundError:
        full, pid = saved.find_archived(sid), None
    if pid:
        raise GuardError(
            f"session {full[:8]} is open, so it is not deleted", detail="close it first"
        )
    intent = WriteIntent("delete for good", f"session {full[:8]}", Consequence.WORKSTATION)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _say({"sid": full, "dry_run": True}, f"would delete {full}")
        return
    saved.delete(full)
    _say({"sid": full, "dry_run": False, "deleted": True}, f"deleted {full}")


@app.command()
def new(
    ctx: typer.Context,
    prompt: Annotated[str, typer.Argument(help="What to ask it.")],
    cwd: Annotated[Path, typer.Option("--cwd", help="Directory it works in.")],
    timeout: Annotated[float | None, typer.Option("--timeout", help="Seconds it may take.")] = None,
    reply_language: Language = None,
    reply_suffix: Suffix = None,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """Start a session and print its answer."""
    if not prompt.strip():
        raise ValidationError("nothing to ask: the prompt is empty")
    if not cwd.is_dir():
        raise ValidationError(f"--cwd {cwd}: not a directory")
    given = {"reply_language": reply_language, "reply_suffix": reply_suffix}
    _configure({**ctx.obj, **given, "timeout": timeout})
    suffix = config.current().directive
    rehearsed = drive.create_session(prompt, cwd.resolve(), dry_run=True, suffix=suffix)[2]
    intent = WriteIntent("start a Codex session", str(cwd.resolve()), Consequence.LOCAL_PROCESS)
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        _say({"dry_run": True, "command": rehearsed}, rehearsed)
        return
    code, thread, text = drive.create_session(prompt, cwd.resolve(), suffix=suffix)
    _answer(code, text)
    _say({"sid": thread, "dry_run": False, "answer": text}, f"{thread or '(no id)'}\n{text}")


@app.command()
def health() -> None:
    """Whether Codex and what it needs are installed. Runs no model."""
    now = config.current()
    needs = ENGINE.requirements()
    missing = [n["program"] for n in needs if n["level"] == "required" and not n["satisfied"]]
    data = {
        "ok": not missing,
        "home": str(now.home),
        "home_exists": now.home.is_dir(),
        "sessions": len(transcripts.load_sessions()),
        "requirements": needs,
    }
    reason = f"missing: {', '.join(missing)}" if missing else None
    get_output().result(data, ok=not missing, message=reason, error="ConfigError")
    if reason:
        raise ConfigError(reason, detail="; ".join(n["install"] for n in needs[:1]))


@config_app.command()
def show(ctx: typer.Context) -> None:
    """Every setting, its value and where it came from."""
    found = config.resolve(options=ctx.obj)
    for warning in found.warnings:
        get_output().warn(warning)
    get_output().table(found.show(), columns=["key", "value", "source", "deprecated"])


@config_app.command()
def example() -> None:
    """A commented configuration file."""
    text = config.PRODUCT.example()
    _say({"example": text}, text)


def main() -> None:
    from opscore.cli import run

    run(app)
