"""``warden``: leases, restarts in step, checkout syncs, heavy-job admission, spare ports.

Every command names who asks (``--for``), so a waiting session can be told who it waits for.
``restart`` (and a ``sync`` that restarts) refuses without ``--confirm-prod-write``: it stops
and starts processes other sessions are talking to. ``lease`` and ``run`` return the exit code
of the command they wrap; under ``--json`` that command's stdout goes to stderr, so stdout
carries one envelope.
"""

from __future__ import annotations

import os
import shlex
from typing import Annotated, Any

import typer
from opscore.errors import ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import get_output

from warden import config, heavy, leases, machine, ports, runtime, services, status
from warden.leases import Mode

app = typer.Typer(
    name="warden",
    help="Coordinate one machine's shared services, checkouts and heavy jobs between sessions.",
    no_args_is_help=True,
)

ForOption = Annotated[
    str, typer.Option("--for", help="Who asks: a session, a person, a job. Shown to waiters.")
]
WaitOption = Annotated[
    float | None,
    typer.Option(
        "--wait", help="Give up after this many seconds (default: wait as needed).", min=0
    ),
]
DryRunOption = Annotated[
    bool, typer.Option("--dry-run", help="Rehearse: say what would happen, do none of it.")
]
ConfirmOption = Annotated[
    bool, typer.Option("--confirm-prod-write", help="Actually restart the services.")
]
ForceOption = Annotated[
    bool,
    typer.Option("--force", help="Restart even when a service did not come idle in time."),
]
CommandArgument = Annotated[list[str], typer.Argument(help="The command, after `--`.")]


def host() -> machine.Host:
    """The machine; tests put a fake in its place."""
    return machine.Host()


def _who(value: str) -> str:
    found = " ".join(value.split())
    if not found:
        raise ValidationError("--for names who asks: a session, a person or a job")
    return found


def _say(message: str) -> None:
    get_output().warn(message)


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    from opscore.output import Output, set_output

    set_output(Output(json_mode=json_mode, quiet=quiet))


def _finish(data: dict[str, Any], code: int, human: str) -> None:
    out = get_output()
    if code:
        out.result(data, ok=False, error="CommandFailed", message=f"exit {code}", human=human)
    else:
        out.result(data, human=human)
    raise SystemExit(code)


@app.command("lease")
def lease(
    resource: Annotated[str, typer.Argument(help="A checkout, a service, or any name.")],
    command: CommandArgument,
    who: ForOption,
    exclusive: Annotated[
        bool, typer.Option("--exclusive", help="Hold it alone (a pull, an edit, a restart).")
    ] = False,
    wait: WaitOption = None,
) -> None:
    """Run a command holding a lease on RESOURCE: shared (readers, e.g. a build) by default."""
    if not command:
        raise ValidationError("give the command after `--`: warden lease NAME --for WHO -- CMD")
    root = runtime.root()
    mode = Mode.EXCLUSIVE if exclusive else Mode.SHARED
    out = get_output()

    def waiting(found: list[dict[str, Any]], waited: float) -> None:
        _say(f"waiting {waited:.0f}s for {resource} ({mode}): held " + leases.describe(found))

    held = leases.acquire(
        root,
        resource,
        mode,
        who=_who(who),
        command=shlex.join(command),
        wait=wait,
        clock=host().clock,
        on_wait=waiting,
    )
    try:
        out.step(f"holding {resource} ({mode})")
        code = machine.spawn(command, stdout_to_stderr=out.json_mode)
    finally:
        held.release()
    _finish(
        {
            "resource": resource,
            "mode": str(mode),
            "waited_s": round(held.waited, 1),
            "exit_code": code,
        },
        code,
        f"{resource}: released ({mode}); exit {code}",
    )


@app.command("restart")
def restart(
    target: Annotated[str, typer.Argument(help="A service or a group.")],
    who: ForOption,
    only: Annotated[
        bool, typer.Option("--only", help="Restart one member of a group alone.")
    ] = False,
    wait: WaitOption = None,
    force: ForceOption = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Restart a service, or a group in its order: leases held, idle awaited, health polled."""
    machine_ = config.current()
    found = services.plan(machine_, target, only=only)
    steps = services.rehearse(machine_, found)
    intent = WriteIntent(
        action=f"restart {', '.join(s.unit for s in found.services)}",
        target=target,
        consequence=Consequence.LOCAL_PROCESS,
    )
    out = get_output()
    if not check_write(intent, dry_run=dry_run, confirmed=confirm):
        out.result(
            {"would_restart": steps, "leases": [f"{r} {m}" for r, m in found.leases()]},
            human="\n".join(_step_said(s) for s in steps),
        )
        return
    outcome = services.restart(
        machine_,
        found,
        host(),
        runtime.root(),
        who=_who(who),
        wait=wait,
        force=force,
        say=_say,
    )
    _report(outcome.rows, outcome.failed)


def _step_said(step: dict[str, Any]) -> str:
    lines = [f"{step['service']}:"]
    if step["idle"]:
        lines.append(f"  wait for idle: {step['idle']}")
    lines += [
        f"  run: {c}" + (f"  (in {step['before_cwd']})" if step["before_cwd"] else "")
        for c in step["before"]
    ]
    lines.append(f"  {step['restart']}")
    lines.append(f"  health: {step['health'] or 'none declared'}")
    return "\n".join(lines)


def _report(rows: list[dict[str, Any]], failed: str | None, extra: Any = None) -> None:
    human = "\n".join(
        f"{r['service']:<20} {r['state']}"
        + (f"  {r['detail']}" if r.get("detail") else "")
        + (f"  `{r['command']}` exit {r['exit_code']}" if r.get("command") else "")
        + "".join(f"\n    {line}" for line in [*r.get("output", []), *r.get("journal", [])])
        for r in rows
    )
    data = extra if extra is not None else {"services": rows}
    if failed:
        get_output().result(
            data,
            ok=False,
            error="RestartError",
            message=f"{failed} failed; stopped there",
            human=human,
        )
        raise services.RestartError(f"{failed} failed; the members after it were not restarted")
    get_output().result(data, human=human or "restarted")


@app.command("sync")
def sync(
    checkout: Annotated[str, typer.Argument(help="A declared checkout.")],
    who: ForOption,
    wait: WaitOption = None,
    force: ForceOption = False,
    dry_run: DryRunOption = False,
    confirm: ConfirmOption = False,
) -> None:
    """Hold a checkout alone (after the builds reading it), run its sync commands, then restart
    the services it declares. Restarting needs --confirm-prod-write; syncing alone does not."""
    machine_ = config.current()
    found = machine_.checkouts.get(checkout)
    if found is None:
        from opscore.errors import NotFoundError

        raise NotFoundError(
            f"no checkout {checkout!r} in {machine_.source}",
            detail="declared: " + (", ".join(sorted(machine_.checkouts)) or "none"),
        )
    plans = [services.plan(machine_, t) for t in found.restart]
    would = {
        "checkout": found.name,
        "sync": [shlex.join(c) for c in found.sync],
        "restart": [s for p in plans for s in services.rehearse(machine_, p)],
    }
    out = get_output()
    if dry_run:
        out.warn(f"dry-run: would sync {found.name}")
        out.result({"would": would})
        return
    if plans:
        intent = WriteIntent(
            action="restart " + ", ".join(s.unit for p in plans for s in p.services),
            target=f"after syncing {found.name}",
            consequence=Consequence.LOCAL_PROCESS,
        )
        check_write(intent, dry_run=False, confirmed=confirm)
    result = services.sync(
        machine_, found, host(), runtime.root(), who=_who(who), wait=wait, force=force, say=_say
    )
    _report(result["restarted"], result.get("failed"), extra=result)


@app.command("run")
def run(
    command: CommandArgument,
    who: ForOption,
    slots: Annotated[int, typer.Option("--slots", help="Slots this job takes.", min=1)] = 1,
    mem_gb: Annotated[
        float, typer.Option("--mem-gb", help="MemAvailable it needs, GiB (at least min_mem_gb).")
    ] = 0.0,
    gpu_mem_gb: Annotated[
        float | None,
        typer.Option("--gpu-mem-gb", help="Free GPU memory it needs, GiB (reads nvidia-smi)."),
    ] = None,
    side: Annotated[
        str | None,
        typer.Option(
            "--side", help="Whose slots: a side declared under heavy.sides.", envvar="WARDEN_SIDE"
        ),
    ] = None,
) -> None:
    """Run a heavy command when its turn comes, a slot is free and the machine has room."""
    if not command:
        raise ValidationError("give the command after `--`: warden run --for WHO -- CMD")
    limits = config.current().need_heavy()
    name, count = heavy.side_of(limits, side)
    h = host()
    root = runtime.root()
    taken, waited, record = heavy.admit(
        root,
        limits,
        h,
        side=name,
        count=count,
        need=heavy.Need(slots, mem_gb, gpu_mem_gb),
        who=_who(who),
        command=command,
        say=_say,
    )
    argv, under = heavy.wrap(limits, command)
    out = get_output()
    out.step(f"starting on side {name} (slots {taken.numbers}) {under}")
    if "without" in under:
        out.warn(f"running {under}")
    try:
        code = machine.spawn(argv, stdout_to_stderr=out.json_mode)
    finally:
        record.unlink(missing_ok=True)
        taken.release()
    _finish(
        {
            "side": name,
            "slots": taken.numbers or None,
            "waited_s": round(waited, 1),
            "under": under,
            "exit_code": code,
        },
        code,
        f"exit {code} (waited {waited:.0f}s, {under})",
    )


@app.command("port")
def port(
    who: ForOption,
    count: Annotated[int, typer.Option("--count", help="How many ports.", min=1)] = 1,
    pid: Annotated[
        int | None,
        typer.Option("--pid", help="Held until this process exits (default: warden's parent)."),
    ] = None,
) -> None:
    """Free TCP ports from the configured range, held until the holder exits or is released."""
    span = config.current().need_ports()
    holder = os.getppid() if pid is None else pid
    found = ports.lease(
        runtime.root(), span, who=_who(who), pid=holder, count=count, now=host().clock.now()
    )
    get_output().result({"ports": found, "pid": holder}, human=" ".join(map(str, found)))


@app.command("release")
def release(
    numbers: Annotated[list[int], typer.Argument(help="Ports to give back.")],
) -> None:
    """Give ports back before their holder exits."""
    gone = ports.release(runtime.root(), numbers)
    left = sorted(set(numbers) - set(gone))
    get_output().result(
        {"released": gone, "not_held": left},
        human=f"released {' '.join(map(str, gone)) or 'none'}"
        + (f"; not held: {' '.join(map(str, left))}" if left else ""),
    )


@app.command("scratch")
def scratch(
    name: Annotated[str, typer.Argument(help="A name for the instance's state.")],
    who: ForOption,
) -> None:
    """A private state directory under the runtime dir, for a test instance of a service."""
    found, made = ports.scratch(runtime.root(), name, who=_who(who), now=host().clock.now())
    get_output().result({"path": str(found), "made": made}, human=str(found))


@app.command("leases")
def leases_() -> None:
    """Every lease held or waited for: resource, mode, who, pid, age."""
    rows = status.lease_rows(runtime.root(), host().clock.now())
    get_output().table(rows, columns=["resource", "mode", "state", "who", "pid", "age", "command"])


@app.command("status")
def status_() -> None:
    """Leases, the heavy queue, the machine's headroom, each service's state and what is stale."""
    h = host()
    found = status.gather(config.current(), h, runtime.root())
    get_output().result(found, human=status.render(found, h.clock.now()))


def main() -> None:
    """Console-script entry point: the shared runner renders errors as one envelope."""
    from opscore.cli import run as shared

    shared(app)
