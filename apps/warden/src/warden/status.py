"""What is held, queued and running on this machine now, and what looks stale."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from warden import heavy, leases, ports, runtime, services
from warden.config import Machine
from warden.machine import Host

STALE_LEASE = 3600.0
"""A lease held longer than this is reported: a build that long is rare, a forgotten shell
holding a checkout is not."""


def lease_rows(root: Path, now: float) -> list[dict[str, Any]]:
    return [
        {
            "resource": r["resource"],
            "mode": r.get("mode"),
            "state": r.get("state"),
            "who": r.get("who"),
            "pid": r.get("pid"),
            "since": r.get("since"),
            "age": runtime.age(float(r.get("since", now)), now),
            "command": r.get("command", ""),
        }
        for r in leases.everything(root)
    ]


def service_rows(machine: Machine, host: Host, root: Path) -> list[dict[str, Any]]:
    heads: dict[str, tuple[str | None, float | None]] = {}
    rows = []
    for s in machine.services.values():
        unit = services.unit_state(s, host)
        health = "undeclared"
        if s.health is not None:
            health = (
                services.healthy(s, host, timeout=0)[0]
                if unit["active"] == "active"
                else f"not checked: unit {unit['active']}"
            )
        row: dict[str, Any] = {
            "service": s.name,
            "unit": s.unit,
            "active": unit["active"],
            "sub": unit["sub"],
            "since": unit["since"],
            "health": health,
            "checkout": s.checkout,
            "stale": None,
        }
        if unit.get("error"):
            row["error"] = unit["error"]
        if s.checkout:
            checkout = machine.checkouts[s.checkout]
            if s.checkout not in heads:
                heads[s.checkout] = (
                    services.head(checkout, host),
                    services.head_moved(checkout, host),
                )
            now_head, moved = heads[s.checkout]
            mark = runtime.read(services.marker(root, s.name))
            if mark and mark.get("head") and now_head and mark["head"] != now_head:
                row["stale"] = (
                    f"{s.checkout} is at {now_head[:12]}, it was restarted at "
                    f"{str(mark['head'])[:12]}"
                )
            elif unit["since"] and moved and moved > unit["since"]:
                row["stale"] = (
                    f"{s.checkout} HEAD moved {runtime.stamp(moved)}, after the unit started "
                    f"{runtime.stamp(unit['since'])}"
                )
        rows.append(row)
    return rows


def checkout_rows(machine: Machine, host: Host) -> list[dict[str, Any]]:
    rows = []
    for c in machine.checkouts.values():
        row: dict[str, Any] = {"checkout": c.name, "path": str(c.path), "timer": c.timer}
        if c.timer:
            row["timer_next"] = services.timer_next(c.timer, host)
        rows.append(row)
    return rows


def heavy_rows(root: Path) -> dict[str, Any]:
    return {
        side: {"running": heavy.running(root, side), "queue": heavy.queue(root, side)}
        for side in heavy.sides(root)
    }


def gather(machine: Machine, host: Host, root: Path) -> dict[str, Any]:
    now = host.clock.now()
    held = lease_rows(root, now)
    found_services = service_rows(machine, host, root)
    stale = [
        f"lease {r['resource']} held {r['age']} by {r['who']} (pid {r['pid']})"
        for r in held
        if r["state"] == "held" and now - float(r["since"] or now) > STALE_LEASE
    ] + [f"service {r['service']}: {r['stale']}" for r in found_services if r["stale"]]
    return {
        "leases": held,
        "heavy": heavy_rows(root),
        "machine": heavy.now_metrics(machine.heavy, host),
        "services": found_services,
        "checkouts": checkout_rows(machine, host),
        "ports": ports.held(root),
        "scratch": ports.scratches(root),
        "stale": stale,
    }


def render(found: dict[str, Any], now: float) -> str:
    m = found["machine"]
    lines = [
        f"machine: load {m['load1']:.1f} on {m['cpus']} CPUs, MemAvailable "
        f"{m['mem_available_gb']} GiB, {m['tmp']} free {m['tmp_free_gb']} GiB",
        "",
        "leases:" if found["leases"] else "leases: none",
    ]
    lines += [
        f"  {r['resource']:<20} {r['mode']:<9} {r['state']:<7} {r['who']} (pid {r['pid']}, "
        f"{r['age']}){'  ' + r['command'] if r['command'] else ''}"
        for r in found["leases"]
    ]
    lines.append("heavy:" if found["heavy"] else "heavy: nothing queued or running")
    for side, rows in found["heavy"].items():
        for r in rows["running"]:
            lines.append(
                f"  {side:<12} running {r.get('who')} (pid {r.get('pid')}, "
                f"{runtime.age(float(r.get('since', now)), now)}, slots {r.get('slots')}) "
                f"{r.get('command', '')}"
            )
        for r in rows["queue"]:
            lines.append(
                f"  {side:<12} queued  #{r.get('ticket')} {r.get('who')} (pid {r.get('pid')}, "
                f"{runtime.age(float(r.get('since', now)), now)}) {r.get('command', '')}"
            )
    lines.append("services:" if found["services"] else "services: none declared")
    for r in found["services"]:
        since = f" since {runtime.stamp(r['since'])}" if r["since"] else ""
        lines.append(
            f"  {r['service']:<20} {r['unit']:<28} {r['active']}/{r['sub']}{since}, "
            f"health {r['health']}" + (f"  ({r['error']})" if r.get("error") else "")
        )
    for r in found["checkouts"]:
        if r.get("timer"):
            nxt = r.get("timer_next")
            lines.append(
                f"checkout {r['checkout']}: timer {r['timer']} next "
                + (runtime.stamp(nxt) if nxt else "never")
            )
    if found["ports"]:
        lines.append(
            "ports: "
            + ", ".join(f"{r['port']} ({r.get('who')}, pid {r.get('pid')})" for r in found["ports"])
        )
    lines.append("stale:" if found["stale"] else "stale: nothing")
    lines += [f"  {s}" for s in found["stale"]]
    return "\n".join(lines)
