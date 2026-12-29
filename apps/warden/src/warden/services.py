"""Restarts in step, and checkout syncs that wait for the builds reading them.

A restart of a group restarts every member, in the group's order, holding:

* a **shared** lease on each member's checkout, so no pull lands mid-restart and a restart
  waits for a pull that is under way;
* an **exclusive** lease on each member, so two sessions never restart it at once.

Leases are always taken checkouts first, then services, each in name order. ``sync`` holds a
checkout and then restarts its services; a restart that took a service first and its checkout
second would wait on that sync while the sync waited on it.

Each member then: waits until it is idle (if it says how), runs its ``before`` commands, is
restarted with ``systemctl --user restart``, and is polled for health. The first member that
fails stops the group, so the members after it are not restarted out of step with it.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import BridgeError, NotFoundError, ValidationError

from warden import leases, runtime
from warden.config import Checkout, Machine, Service
from warden.leases import Mode
from warden.machine import Host

JOURNAL_LINES = 20


class RestartError(BridgeError):
    """A member could not be restarted healthy; the group stopped there."""

    exit_code = 69  # EX_UNAVAILABLE


class IdleError(BridgeError):
    """A service did not come idle in time and ``--force`` was not given."""

    exit_code = 75


@dataclass(frozen=True)
class Plan:
    target: str
    group: str | None
    services: tuple[Service, ...]
    checkouts: tuple[str, ...]

    def leases(self, held: Sequence[str] = ()) -> list[tuple[str, Mode]]:
        """Checkouts shared then services exclusive, each in name order; ``held`` skipped."""
        return [(c, Mode.SHARED) for c in sorted(self.checkouts) if c not in held] + [
            (s.name, Mode.EXCLUSIVE) for s in sorted(self.services, key=lambda s: s.name)
        ]


def plan(machine: Machine, target: str, *, only: bool = False) -> Plan:
    """What restarting ``target`` restarts: a group's members in order, or one service. A lone
    member of a group is refused, naming the group, unless ``only``."""
    if target in machine.groups:
        group = machine.groups[target]
        members = tuple(machine.services[name] for name in group.services)
        name: str | None = group.name
    elif target in machine.services:
        group_ = machine.group_of(target)
        if group_ is not None and not only:
            raise ValidationError(
                f"{target} restarts with group {group_.name} ({', '.join(group_.services)}): "
                f"restart {group_.name}, or pass --only to restart {target} alone",
                detail="a group is restarted together so its members run the same version",
            )
        members = (machine.services[target],)
        name = group_.name if group_ else None
    else:
        known = sorted([*machine.services, *machine.groups])
        raise NotFoundError(
            f"no service or group {target!r} in {machine.source}",
            detail="declared: " + (", ".join(known) or "none"),
        )
    checkouts = tuple(sorted({s.checkout for s in members if s.checkout}))
    return Plan(target, name, members, checkouts)


def before_cwd(machine: Machine, service: Service) -> str | None:
    if service.before_cwd is not None:
        found = machine.checkouts.get(service.before_cwd)
        return str(found.path) if found else service.before_cwd
    if service.checkout:
        return str(machine.checkouts[service.checkout].path)
    return None


def rehearse(machine: Machine, found: Plan) -> list[dict[str, Any]]:
    """What a restart would do, step by step, doing none of it."""
    rows = []
    for s in found.services:
        rows.append(
            {
                "service": s.name,
                "unit": s.unit,
                "idle": _idle_said(s.idle),
                "before": [shlex.join(c) for c in s.before],
                "before_cwd": before_cwd(machine, s) if s.before else None,
                "restart": shlex.join(["systemctl", "--user", "restart", s.unit]),
                "health": s.health,
            }
        )
    return rows


def _idle_said(idle: str | tuple[str, ...] | None) -> str | None:
    if idle is None:
        return None
    return idle if isinstance(idle, str) else shlex.join(idle)


def is_idle(service: Service, host: Host) -> tuple[bool, str]:
    """Whether ``service`` is between requests now, and what it said.

    A URL answers ``{"idle": bool, "in_flight": int, "streams": int}``; only 200 with
    ``idle: true`` is idle. A command is idle when it exits 0."""
    if service.idle is None:
        return True, "no idle check declared"
    if isinstance(service.idle, tuple):
        done = host.runner.run(service.idle, timeout=30)
        return done.returncode == 0, f"exit {done.returncode}"
    answer = host.runner.get(service.idle, timeout=5)
    if answer is None:
        return False, "no answer"
    status, body = answer
    try:
        said = json.loads(body) if body else {}
    except ValueError:
        said = {}
    if not isinstance(said, dict):
        said = {}
    detail = f"HTTP {status}" + "".join(
        f", {k} {said[k]}" for k in ("in_flight", "streams") if k in said
    )
    return status == 200 and said.get("idle") is True, detail


def wait_idle(
    services: Sequence[Service],
    host: Host,
    say: Callable[[str], None],
) -> tuple[bool, str]:
    """Wait until every one of ``services`` that can say so is idle **at the same moment**,
    up to the longest of their ``idle_timeout``. Returns whether it came, and the last word."""
    checked = [s for s in services if s.idle is not None]
    if not checked:
        return True, ""
    bound = max(s.idle_timeout for s in checked)
    start = host.clock.now()
    told = -10.0
    while True:
        busy = []
        for s in checked:
            idle, detail = is_idle(s, host)
            if not idle:
                busy.append(f"{s.name} ({detail})")
        if not busy:
            return True, ""
        waited = host.clock.now() - start
        if waited >= bound:
            return False, ", ".join(busy)
        if waited - told >= 10:
            told = waited
            say("waiting for idle: " + ", ".join(busy))
        host.clock.sleep(1.0)


def journal(service: Service, host: Host) -> list[str]:
    done = host.runner.run(
        [
            "journalctl",
            "--user",
            "-u",
            service.unit,
            "-n",
            str(JOURNAL_LINES),
            "--no-pager",
            "-o",
            "short-iso",
        ],
        timeout=30,
    )
    return done.tail(JOURNAL_LINES)


def healthy(service: Service, host: Host, *, timeout: float | None = None) -> tuple[str, str]:
    """``("healthy" | "unhealthy" | "undeclared", detail)``, polling up to its health_timeout."""
    if service.health is None:
        return "undeclared", "no health URL declared"
    bound = service.health_timeout if timeout is None else timeout
    start = host.clock.now()
    last = "no answer"
    while True:
        answer = host.runner.get(service.health, timeout=5)
        if answer is not None and 200 <= answer[0] < 300:
            return "healthy", f"HTTP {answer[0]}"
        last = "no answer" if answer is None else f"HTTP {answer[0]}"
        if host.clock.now() - start >= bound:
            return "unhealthy", f"{last} after {bound:g} s"
        host.clock.sleep(1.0)


def head(checkout: Checkout, host: Host) -> str | None:
    done = host.runner.run(["git", "-C", str(checkout.path), "rev-parse", "HEAD"], timeout=30)
    return done.stdout.strip() or None if done.returncode == 0 else None


def head_moved(checkout: Checkout, host: Host) -> float | None:
    """When HEAD last moved here (its reflog), else its last commit's time."""
    done = host.runner.run(
        ["git", "-C", str(checkout.path), "reflog", "-1", "--date=unix", "--format=%gd"],
        timeout=30,
    )
    text = done.stdout.strip()
    if done.returncode == 0 and text.endswith("}") and "@{" in text:
        try:
            return float(text[text.index("@{") + 2 : -1])
        except ValueError:
            pass
    done = host.runner.run(["git", "-C", str(checkout.path), "log", "-1", "--format=%ct"])
    try:
        return float(done.stdout.strip()) if done.returncode == 0 else None
    except ValueError:
        return None


def marker(root: Path, service: str) -> Path:
    return root / "services" / f"{service}.json"


@dataclass
class Outcome:
    rows: list[dict[str, Any]] = field(default_factory=list)
    failed: str | None = None


def restart(
    machine: Machine,
    found: Plan,
    host: Host,
    root: Path,
    *,
    who: str,
    wait: float | None,
    force: bool,
    held: Sequence[str] = (),
    say: Callable[[str], None],
) -> Outcome:
    """Restart every member of ``found`` in order, holding its leases. Stops at the first
    failure; the rows say what each member came to, ``failed`` which one stopped it."""

    def waiting(found_holders: list[dict[str, Any]], waited: float) -> None:
        say(f"waiting {waited:.0f}s for a lease: held " + leases.describe(found_holders))

    with leases.holding(
        root,
        found.leases(held),
        who=who,
        command=f"warden restart {found.target}",
        wait=wait,
        clock=host.clock,
        on_wait=waiting,
    ):
        came, busy = wait_idle(found.services, host, say)
        if not came and not force:
            raise IdleError(
                f"{found.target}: not idle within its idle_timeout: {busy}",
                detail="nothing was restarted; try again, or pass --force to restart anyway",
            )
        outcome = Outcome()
        if not came:
            say(f"not idle ({busy}); restarting anyway (--force)")
        for i, s in enumerate(found.services):
            if i and s.idle is not None:
                again, busy = wait_idle([s], host, say)
                if not again:
                    say(f"{s.name} not idle ({busy}); restarting it anyway, the group is half done")
            row = _one(machine, s, host, root, who=who, say=say)
            outcome.rows.append(row)
            if row["state"] not in ("healthy", "undeclared"):
                outcome.failed = s.name
                outcome.rows += [
                    {"service": rest.name, "unit": rest.unit, "state": "not restarted"}
                    for rest in found.services[i + 1 :]
                ]
                break
        return outcome


def _one(
    machine: Machine, s: Service, host: Host, root: Path, *, who: str, say: Callable[[str], None]
) -> dict[str, Any]:
    row: dict[str, Any] = {"service": s.name, "unit": s.unit}
    cwd = before_cwd(machine, s)
    for command in s.before:
        say(f"{s.name}: {shlex.join(command)}")
        done = host.runner.run(command, cwd=cwd, timeout=600)
        if done.returncode != 0:
            return {
                **row,
                "state": "before failed",
                "command": shlex.join(command),
                "exit_code": done.returncode,
                "output": done.tail(),
            }
    say(f"{s.name}: systemctl --user restart {s.unit}")
    done = host.runner.run(["systemctl", "--user", "restart", s.unit], timeout=300)
    checkout = machine.checkouts.get(s.checkout) if s.checkout else None
    runtime.write(
        marker(root, s.name),
        {
            "at": host.clock.now(),
            "who": who,
            "head": head(checkout, host) if checkout else None,
        },
    )
    if done.returncode != 0:
        return {
            **row,
            "state": "restart failed",
            "exit_code": done.returncode,
            "output": done.tail(5),
            "journal": journal(s, host),
        }
    state, detail = healthy(s, host)
    row.update(state=state, detail=detail)
    if state == "unhealthy":
        row["journal"] = journal(s, host)
    return row


def unit_state(service: Service, host: Host) -> dict[str, Any]:
    """``ActiveState``, ``SubState`` and when it last became active (unix seconds)."""
    done = host.runner.run(
        [
            "systemctl",
            "--user",
            "show",
            "-p",
            "ActiveState,SubState,ActiveEnterTimestamp",
            "--timestamp=unix",
            service.unit,
        ],
        timeout=30,
    )
    values = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    since = values.get("ActiveEnterTimestamp", "").lstrip("@")
    try:
        started = float(since) if since else None
    except ValueError:
        started = None
    found: dict[str, Any] = {
        "active": values.get("ActiveState", "unknown"),
        "sub": values.get("SubState", ""),
        "since": started,
    }
    if done.returncode != 0:
        found["error"] = " ".join(done.tail(3)) or f"systemctl exit {done.returncode}"
    return found


def timer_next(unit: str, host: Host) -> float | None:
    """When ``unit`` (a timer) next fires, unix seconds; ``None`` when it does not."""
    done = host.runner.run(
        ["systemctl", "--user", "list-timers", "--all", "--no-pager", "-o", "json", unit],
        timeout=30,
    )
    try:
        rows = json.loads(done.stdout) if done.returncode == 0 else []
    except ValueError:
        rows = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("unit") == unit and r.get("next"):
            return float(r["next"]) / 1_000_000
    return None


def sync(
    machine: Machine,
    checkout: Checkout,
    host: Host,
    root: Path,
    *,
    who: str,
    wait: float | None,
    force: bool,
    say: Callable[[str], None],
) -> dict[str, Any]:
    """Hold ``checkout`` exclusively (after the builds reading it), run its ``sync`` commands,
    then restart what it declares, still holding it."""
    if not checkout.sync:
        raise ValidationError(
            f"checkout {checkout.name} declares no `sync` commands",
            detail='warden has none of its own: sync = [["git", "pull", "--ff-only"]]',
        )

    def waiting(found_holders: list[dict[str, Any]], waited: float) -> None:
        say(f"waiting {waited:.0f}s for {checkout.name}: held " + leases.describe(found_holders))

    result: dict[str, Any] = {"checkout": checkout.name, "ran": [], "restarted": []}
    with leases.holding(
        root,
        [(checkout.name, Mode.EXCLUSIVE)],
        who=who,
        command=f"warden sync {checkout.name}",
        wait=wait,
        clock=host.clock,
        on_wait=waiting,
    ):
        for command in checkout.sync:
            say(f"{checkout.name}: {shlex.join(command)}")
            done = host.runner.run(command, cwd=str(checkout.path), timeout=900)
            step = {"command": shlex.join(command), "exit_code": done.returncode}
            result["ran"].append(step)
            if done.returncode != 0:
                step["output"] = done.tail()
                raise RestartError(
                    f"{checkout.name}: `{shlex.join(command)}` failed (exit {done.returncode})"
                    + ("; nothing was restarted" if checkout.restart else ""),
                    detail="\n".join(done.tail()),
                )
        for target in checkout.restart:
            found = plan(machine, target)
            outcome = restart(
                machine,
                found,
                host,
                root,
                who=who,
                wait=wait,
                force=force,
                held=[checkout.name],
                say=say,
            )
            result["restarted"] += outcome.rows
            if outcome.failed:
                result["failed"] = outcome.failed
                break
    return result
