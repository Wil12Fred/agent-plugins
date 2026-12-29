"""``agent-sessions sessions``: the sessions of every installed engine."""

from __future__ import annotations

import json
import sys
import time
from contextvars import ContextVar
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
CloseOption = Annotated[
    bool, typer.Option("--close", help="Close it first when it is open in a terminal.")
]
EffortOption = Annotated[str, typer.Option("--effort", help="How hard it thinks: low, high…")]
SidArgument = Annotated[str, typer.Argument(help="Full session id or a unique prefix.")]


def _context(row: dict[str, Any]) -> str:
    """``2.3k / 65.5k``: what the model holds, and the most it can when its engine says."""
    parts = [row.get("context_tokens"), row.get("context_window")]
    if not parts[0]:
        return ""
    return " / ".join(f"{n / 1000:.1f}k" if n else "?" for n in parts)


_client: ContextVar[str] = ContextVar("client", default="")
"""Who this command acts for, set anew by each one."""


@app.callback()
def _group(
    client: Annotated[
        str,
        typer.Option(
            "--as", help="Act for this client: only the sessions of its `projects` exist for it."
        ),
    ] = "",
) -> None:
    """Sessions: list, read, send, stop, close, archive, open."""
    _client.set(client)


def _sessions() -> Sessions:
    return core.sessions_only(settings_mod.load(), cli_common.current(), client=_client.get())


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
    of_app: Annotated[
        str, typer.Option("--app", help="Only those of this application (a profile's `app`).")
    ] = "",
    limit: Annotated[int, typer.Option("--limit", help="Max sessions per engine.")] = 10,
    archived: Annotated[
        bool, typer.Option("--archived", help="Only the archived ones, which can come back.")
    ] = False,
) -> None:
    """List sessions with their opening prompt as the title."""
    found = _sessions()
    if engine != "all":
        _engine(found, engine)
    if archived:
        rows = found.archived(engine=engine, limit=limit, query=query, app=of_app)
        if not get_output().json_mode:
            rows = [{**r, "context": _context(r)} for r in rows]
        get_output().table(rows, columns=COLUMNS, title="archived sessions")
        return
    rows = found.list_all(
        project=project,
        all_projects=all_projects,
        live_only=live,
        engine=engine,
        limit=limit,
        query=query,
        app=of_app,
    )
    rows = [{**r, "doing": found.doing(r)} for r in rows]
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


@app.command("watch")
def watch(
    sid: SidArgument,
    seconds: Annotated[
        float, typer.Option("--for", help="Stop after N seconds; 0: until interrupted.")
    ] = 0,
    every: Annotated[float, typer.Option("--every", help="Seconds between looks.")] = 1,
) -> None:
    """Follow what a session is doing: its newest turn, again at each change.

    With ``--json``, one ``{running, since, steps}`` per line, with no envelope: it is a
    stream. Reads a transcript; runs nothing."""
    found = _sessions()
    owned = found.owner(sid)
    if not owned:
        raise NotFoundError(f"session not found: {sid!r}")
    engine, full = owned
    read = getattr(engine, "activity", None)
    if read is None:
        raise ValidationError(f"{engine.label} cannot say what a session is doing")
    end = time.monotonic() + seconds if seconds > 0 else None
    shown: Any = None
    complete = found.mode_words(engine, full)
    while True:
        now = complete(read(full))
        if now != shown:
            typer.echo(json.dumps(now) if get_output().json_mode else _steps(now))
            shown = now
        if end is not None and time.monotonic() >= end:
            return
        time.sleep(max(0.1, every))


@app.command("events")
def events_(
    seconds: Annotated[
        float, typer.Option("--for", help="Stop after N seconds; 0: until interrupted.")
    ] = 0,
    looking: Annotated[
        bool,
        typer.Option("--looking", help="Look for changes in a loop, not from the kernel."),
    ] = False,
) -> None:
    """Follow every session as it changes: one JSON line per change, ``{change, sid, engine,
    row}``, ``row`` as ``list`` gives it (``null``: no longer listed). ``{"change": "resync"}``
    first, and whenever changes may have been missed: read the listing again then.

    It is a stream, with no envelope, ``--json`` or not. Reads files; runs nothing."""
    from agent_sessions import events

    end = time.monotonic() + seconds if seconds > 0 else None

    def emit(event: dict[str, Any]) -> None:
        typer.echo(json.dumps(event))

    events.follow(
        _sessions(),
        emit,
        kernel=not looking,
        until=lambda: end is not None and time.monotonic() >= end,
    )


def _steps(now: dict[str, Any]) -> str:
    head = "working" if now["running"] else "not working"
    lines = [
        f"  [{s['state']}] " + ": ".join(p for p in (s.get("name"), s["text"]) if p)
        for s in now["steps"]
    ]
    return "\n".join([head, *lines])


@app.command("inside")
def inside(
    sid: SidArgument,
    key: Annotated[str, typer.Argument(help="One of them, to look at; none: list them.")] = "",
) -> None:
    """The subagents a session runs and the commands it left in the background; with the id of
    one, what it is doing. Reads what the engine keeps; runs nothing."""
    owned = _sessions().owner(sid)
    if not owned:
        raise NotFoundError(f"session not found: {sid!r}")
    engine, full = owned
    read = getattr(engine, "look" if key else "inside", None)
    if read is None:
        raise ValidationError(f"{engine.label} cannot say what runs inside a session")
    if not key:
        get_output().table(
            read(full), columns=["id", "kind", "state", "name"], title="inside the session"
        )
        return
    one = read(full, key)
    if one is None:
        raise NotFoundError(f"nothing called {key!r} in session {full[:8]}")
    human = (
        one["output"] if "output" in one else _steps({"running": one["state"] == "running", **one})
    )
    get_output().result(one, human=human)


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
    plain: Annotated[
        bool, typer.Option("--plain", help="The words as they are, with no reply directive.")
    ] = False,
    model: Annotated[
        str, typer.Option("--model", help="The model a closed session goes on with.")
    ] = "",
    effort: EffortOption = "",
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Send an instruction to a session and print its answer."""
    text = " ".join(instruction).strip()
    if not text:
        raise ValidationError("empty instruction")
    if (model or effort) and (why := _sessions().model_refusal(sid)):
        raise ValidationError(why)
    if not permitted(
        Consequence.EXTERNAL,
        f"run an agent instruction ({text[:60]!r})",
        f"session {sid}",
        {"sid": sid, "instruction": text},
        dry_run=dry_run,
        confirm=confirm,
    ):
        return
    out = _sessions().dispatch(
        f"{sid} {text}", wait=wait, fork=fork, plain=plain, model=model, effort=effort
    )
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
        done, out = _sessions().halt(sid)
        get_output().result({"sid": sid, "stopped": done, "result": out}, human=out)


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
    sid: SidArgument,
    close: CloseOption = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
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
        found = _sessions()
        out = found.archive(sid, close=close)
        # In words it can be a refusal: whether it was done is looked at, not read.
        done = found.is_archived(sid)
        get_output().result({"sid": sid, "archived": done, "result": out}, human=out)


@app.command("rename")
def rename(
    sid: SidArgument,
    name: Annotated[str, typer.Argument(help="Its new name.")],
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Name a session, in its engine's own program too; a worker's own session is refused."""
    if permitted(
        Consequence.WORKSTATION,
        "rename the session",
        f"session {sid}",
        {"sid": sid, "name": name, "renamed": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        done, out = _sessions().rename(sid, name)
        get_output().result({"sid": sid, "renamed": done, "result": out}, human=out)


@app.command("switch")
def switch(
    sid: SidArgument,
    model: Annotated[str, typer.Option("--model", help="The model it goes on with.")] = "",
    effort: EffortOption = "",
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Give an open session another model or effort. A closed one takes them with ``send``."""
    if not (model or effort):
        raise ValidationError("say --model, --effort or both")
    if permitted(
        Consequence.WORKSTATION,
        "change what the session runs on",
        f"session {sid}",
        {"sid": sid, "model": model, "effort": effort, "switched": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        data = _sessions().switch(sid, model, effort)
        human = data["result"] or "it is closed: give them with `send`"
        get_output().result({"sid": sid, **data}, human=human)


@app.command("answer")
def answer(sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False) -> None:
    """Answer the form a session shows. Reads ``{"id", "answers": [{"choices": [0], "text": ""}]}``
    from stdin: a person's words must not show in the list of processes."""
    try:
        given = json.load(sys.stdin)
    except ValueError:
        given = None
    if not isinstance(given, dict) or not isinstance(given.get("id"), str):
        raise ValidationError('send {"id", "answers"} as JSON on stdin')
    if permitted(
        Consequence.WORKSTATION,
        "answer what the session asks",
        f"session {sid}",
        {"sid": sid, "answered": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        data = _sessions().answer(sid, given["id"], given.get("answers"))
        get_output().result({"sid": sid, **data}, human=data["result"])


@app.command("approve")
def approve(
    sid: SidArgument,
    call: Annotated[str, typer.Option("--id", help="The call asked for: needs.permission.id.")],
    allow: Annotated[
        bool, typer.Option("--allow/--deny", help="Allow it this once, or refuse it.")
    ],
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Answer what an open session asks permission for: allow the call this once, or refuse it."""
    if permitted(
        Consequence.WORKSTATION,
        "allow what the session asks" if allow else "refuse what the session asks",
        f"session {sid}",
        {"sid": sid, "done": False, "allowed": allow},
        dry_run=dry_run,
        confirm=confirm,
    ):
        data = _sessions().approve(sid, call, allow)
        get_output().result({"sid": sid, **data}, human=data["result"])


@app.command("mode")
def mode(
    sid: SidArgument,
    wanted: Annotated[str, typer.Argument(metavar="MODE", help="manual|acceptEdits|plan|auto.")],
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Give an open session another permission mode, read back from its terminal."""
    if permitted(
        Consequence.WORKSTATION,
        "change what the session may do without asking",
        f"session {sid}",
        {"sid": sid, "mode": wanted, "changed": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        data = _sessions().mode(sid, wanted)
        get_output().result({"sid": sid, **data}, human=data["result"])


@app.command("unarchive")
def unarchive(
    sid: SidArgument, dry_run: DryRunOption = False, confirm: ConfirmOption = False
) -> None:
    """Bring an archived session back to the listings (``list --archived`` shows them)."""
    if permitted(
        Consequence.WORKSTATION,
        "bring the session back",
        f"session {sid}",
        {"sid": sid, "archived": True},
        dry_run=dry_run,
        confirm=confirm,
    ):
        out = _sessions().unarchive(sid)
        get_output().result({"sid": sid, "result": out}, human=out)


@app.command("delete")
def delete(
    sid: SidArgument,
    close: CloseOption = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Delete a closed or an archived session for good, transcript included; a worker's own
    session is refused."""
    if permitted(
        Consequence.WORKSTATION,
        "delete the session for good",
        f"session {sid}",
        {"sid": sid, "deleted": False},
        dry_run=dry_run,
        confirm=confirm,
    ):
        found = _sessions()
        out = found.delete(sid, close=close)
        # In words it can be a refusal: whether it was done is looked at, not read.
        done = found.owner(sid) is None and not found.is_archived(sid)
        get_output().result({"sid": sid, "deleted": done, "result": out}, human=out)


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


@app.command("folders")
def folders() -> None:
    """The folders an engine was told to trust, the last worked in first: where ``new --cwd``
    starts a session that waits at no question."""
    rows = [{**f, "engines": ", ".join(f["engines"])} for f in _sessions().folders()]
    get_output().table(rows, columns=["path", "engines"], title="trusted folders")


@app.command("models")
def models(
    engine: Annotated[str, typer.Option("--engine", help="Whose models.")],
    cwd: Annotated[Path, typer.Option("--cwd", help="Where the session runs.")],
) -> None:
    """The models a session of an engine can run on in a folder, and which it gets by default."""
    found = _sessions()
    data = found.models_in(_engine(found, engine), cwd.expanduser().resolve())
    lines = [f"default: {data['default'] or '(the program chooses)'}"]
    lines += [f"{one['id']}  {one['label']}" for one in data["models"]]
    get_output().result(data, human="\n".join(lines))


@app.command("skills")
def skills(
    engine: Annotated[str, typer.Option("--engine", help="Whose skills.")],
    cwd: Annotated[Path, typer.Option("--cwd", help="Where the session runs.")],
) -> None:
    """What can be called by name in a session of an engine in a folder."""
    found = _sessions()
    rows = found.skills(_engine(found, engine), cwd.expanduser().resolve())
    get_output().table(rows, columns=["call", "description"], title="skills")


@app.command("new")
def new(
    prompt: Annotated[list[str], typer.Argument(help="Opening prompt for the session.")],
    engine: Annotated[str, typer.Option("--engine", help="Default: by its first word.")] = "",
    model: Annotated[str, typer.Option("--model", help="A model of that engine.")] = "",
    effort: EffortOption = "",
    terminal: Annotated[str, typer.Option("--terminal", help="Where to open it.")] = "",
    cwd: Annotated[Path | None, typer.Option("--cwd", help="Where it runs.")] = None,
    plain: Annotated[
        bool, typer.Option("--plain", help="The words as they are, for no channel.")
    ] = False,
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
    sid, where, answer = found.start(
        *chosen, model=model, effort=effort, terminal=terminal, cwd=cwd, plain=plain
    )
    if not sid:
        raise ValidationError(answer or where)
    human = f"{sid} → {where}" + (f"\n\n{answer}" if answer else "")
    data = {"engine": chosen[0].key, "sid": sid, "where": where, "response": answer}
    get_output().result(data, human=human)
