"""The model as figure specs: a ``graph`` for the map, a ``sequence-diagram`` for each flow.

A figure is a JSON object with ``kind``, ``title``, the kind's own keys, ``alt`` and
``caption``. Its bounds (labels of at most 80 characters, at most 40 nodes, 8 participants,
60 messages) are kept here by shortening, and the caption says when something was left out.

Whether a figure is valid is not decided here: the specs are piped to a command configured on
this machine, ``CODEMAP_FIGURE_CHECK``, run through the shell, which reads the JSON array on
stdin and exits 0 when every figure is valid. Unset, ``codemap figures`` refuses; ``alt`` is
checked here every time all the same.
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any

from opscore.errors import ConfigError, ValidationError

from codemap.words import check_alt, effect_words, fit, short

CHECK_VARIABLE = "CODEMAP_FIGURE_CHECK"
MAX_LABEL = 80
MAX_NODES = 40
MAX_PARTICIPANTS = 8
MAX_MESSAGES = 60
CHECK_TIMEOUT = 120.0

_KIND_WORD = {
    "table": "table",
    "queue": "queue",
    "http": "service",
    "code": "code",
    "route": "route",
}


def _label(text: str) -> str:
    return fit(text, MAX_LABEL)


def map_figure(model: dict[str, Any]) -> dict[str, Any]:
    degree: dict[str, int] = {n["id"]: 0 for n in model["nodes"]}
    for edge in model["edges"]:
        degree[edge["from"]] += 1
        degree[edge["to"]] += 1
    nodes = model["nodes"]
    kept = nodes
    if len(nodes) > MAX_NODES:
        ranked = sorted(nodes, key=lambda n: (-degree[n["id"]], n["id"]))[:MAX_NODES]
        keep = {n["id"] for n in ranked}
        kept = [n for n in nodes if n["id"] in keep]
    ids = {n["id"]: f"n{i}" for i, n in enumerate(kept)}
    pairs: dict[tuple[str, str], list[str]] = {}
    for edge in model["edges"]:
        if edge["from"] in ids and edge["to"] in ids:
            words = pairs.setdefault((ids[edge["from"]], ids[edge["to"]]), [])
            if edge["access"] not in words:
                words.append(edge["access"])
    counts = {k: sum(1 for n in nodes if n["kind"] == k) for k in _KIND_WORD}
    alt = fit(
        f"Service map of {model['app']}: {counts['route']} routes, {counts['table']} tables, "
        f"{counts['queue']} queues and {counts['http']} outside services, with an arrow from each "
        "route or piece of code to what it reads, writes, queues or calls."
    )
    caption = f"What the source of {model['app']} reaches, as read by codemap scan."
    if len(kept) < len(nodes):
        caption += f" {len(kept)} of {len(nodes)} nodes are shown, the most connected."
    return {
        "kind": "graph",
        "title": _label(f"Service map of {model['app']}"),
        "nodes": [
            {
                "id": ids[n["id"]],
                "label": _label(
                    n["label"]
                    if n["kind"] == "route"
                    else f"{n['label']} ({_KIND_WORD[n['kind']]})"
                ),
            }
            for n in kept
        ],
        "edges": [
            {"from": a, "to": b, "weight": _label("/".join(w))} for (a, b), w in pairs.items()
        ],
        "directed": True,
        "alt": check_alt(alt, "map figure"),
        "caption": caption,
    }


def flow_figure(flow: dict[str, Any]) -> dict[str, Any]:
    handler = flow["handler"]
    order: list[str] = ["client"]
    if handler:
        order.append(handler)
    for step in flow["steps"]:
        if step["step"] == "call":
            for fid in (step["from"], step["to"]):
                if fid not in order:
                    order.append(fid)
    targets = []
    for effect in flow["effects"]:
        key = f"{effect['kind']}:{effect['target']}"
        if key not in targets:
            targets.append(key)
    group: dict[str, str] = {k: k for k in order + targets}
    names: dict[str, str] = {"client": "Client"}
    for fid in order[1:]:
        names[fid] = short(fid)
    for key in targets:
        kind, target = key.split(":", 1)
        names[key] = f"{_KIND_WORD[kind]} {target}" if kind != "http" else target
    merged: list[str] = []
    if len(order) + len(targets) > MAX_PARTICIPANTS:
        for fid in order[2:]:
            group[fid] = "app"
        names["app"] = "the app's other code"
        merged.append("the functions after the handler are one participant")
    shown = list(dict.fromkeys(group[k] for k in order + targets))
    if len(shown) > MAX_PARTICIPANTS:
        for key in targets:
            group[key] = "kind:" + key.split(":", 1)[0]
            names[group[key]] = {"table": "tables", "queue": "queues", "http": "outside services"}[
                key.split(":", 1)[0]
            ]
        merged.append("what it reaches is grouped by kind")
        shown = list(dict.fromkeys(group[k] for k in order + targets))
    participants = _unique([_label(names[k]) for k in shown])
    who = dict(zip(shown, participants, strict=True))

    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    t = 0

    def say(a: str, b: str, text: str, style: str = "solid") -> None:
        nonlocal t
        t += 1
        if who[group[a]] == who[group[b]]:
            events.append({"on": who[group[a]], "at": t, "label": _label(text)})
        else:
            messages.append(
                {
                    "from": who[group[a]],
                    "to": who[group[b]],
                    "sent": t,
                    "label": _label(text),
                    "style": style,
                }
            )

    if handler:
        say("client", handler, flow["route"])
    for step in flow["steps"]:
        if step["step"] == "call":
            say(step["from"], step["to"], step["call"])
        else:
            effect = flow["effects"][step["effect"]]
            said = f"{effect['access']} {effect['target']}" + (
                effect.get("detail", "") if effect["kind"] == "http" else ""
            )
            say(effect["in"], f"{effect['kind']}:{effect['target']}", said)
    if handler:
        say(handler, "client", "response", "dashed")
    left = 0
    if len(messages) + len(events) > MAX_MESSAGES:
        left = len(messages) + len(events) - MAX_MESSAGES
        keep = sorted([m["sent"] for m in messages] + [e["at"] for e in events])[:MAX_MESSAGES]
        messages = [m for m in messages if m["sent"] in keep]
        events = [e for e in events if e["at"] in keep]
    reached = sorted({effect_words(e) for e in flow["effects"]})
    alt = fit(
        f"Sequence of {flow['route']}: the client calls {short(handler)}"
        + (
            f", which in turn {', '.join(reached)}."
            if reached
            else ", which reaches no table, queue or outside service found."
        )
    )
    caption = f"{flow['route']}, followed to depth {flow['depth_limit']} by codemap."
    if merged:
        caption += " To fit, " + " and ".join(merged) + "."
    if left:
        caption += f" The last {left} steps are left out."
    if flow["unfollowed"]:
        n = len(flow["unfollowed"])
        caption += f" {n} call{'s were' if n != 1 else ' was'} not followed; the model lists them."
    figure: dict[str, Any] = {
        "kind": "sequence-diagram",
        "title": _label(flow["route"]),
        "participants": participants,
        "direction": "down",
        "alt": check_alt(alt, f"figure of {flow['route']}"),
        "caption": caption,
    }
    if messages:
        figure["messages"] = messages
    if events or not messages:
        figure["events"] = events or [{"on": participants[0], "at": 1, "label": "no step found"}]
    return figure


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for name in names:
        if name in seen:
            seen[name] += 1
            name = _label(f"{name} ({seen[name]})")
        else:
            seen[name] = 1
        out.append(name)
    return out


def figures(model: dict[str, Any]) -> list[dict[str, Any]]:
    """Every figure of a model, each ``alt`` checked."""
    out = [map_figure(model), *(flow_figure(flow) for flow in model["flows"])]
    for i, figure in enumerate(out):
        check_alt(figure.get("alt"), f"figure {i}")
        if not isinstance(figure.get("caption"), str) or not figure["caption"].strip():
            raise ValidationError(f"figure {i}: no caption")
    return out


def check_command(given: str | None) -> str:
    """The command that validates figures: ``given``, else the variable; refuse when neither."""
    command = given if given is not None else os.environ.get(CHECK_VARIABLE)
    if command is None or not command.strip():
        raise ConfigError(
            f"{CHECK_VARIABLE} is {'empty' if command is not None else 'not set'}: set it to a "
            "command that reads the figures as a JSON array on stdin and exits 0 when they are "
            "valid, or pass --no-validate to write them unchecked",
        )
    return command


def run_check(specs: list[dict[str, Any]], command: str) -> None:
    """Pipe ``specs`` to ``command``; a non-zero exit is an error carrying its stderr."""
    try:
        done = subprocess.run(
            command,
            shell=True,
            input=json.dumps(specs, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValidationError(
            f"the figure check did not finish in {CHECK_TIMEOUT:.0f} s", detail=f"{CHECK_VARIABLE}"
        ) from None
    if done.returncode != 0:
        said = (done.stderr.strip() or done.stdout.strip() or "(it said nothing)")[-2000:]
        raise ValidationError(
            f"the figure check refused the figures (exit {done.returncode})", detail=said
        )
