"""The model as Mermaid: one flowchart for the map, one sequence diagram for each flow."""

from __future__ import annotations

from typing import Any

from codemap.words import short

_SHAPES = {
    "route": ("[", "]"),
    "table": ("[(", ")]"),
    "queue": ("{{", "}}"),
    "http": (">", "]"),
    "code": ("([", "])"),
}


def label(text: str) -> str:
    """Text Mermaid shows as written: quoted, its own quotes and brackets as entities."""
    escaped = (
        text.replace("&", "#amp;").replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")
    )
    return f'"{escaped}"'


def flowchart(model: dict[str, Any]) -> str:
    ids = {node["id"]: f"n{i}" for i, node in enumerate(model["nodes"])}
    lines = ["flowchart LR"]
    for node in model["nodes"]:
        left, right = _SHAPES[node["kind"]]
        lines.append(f"  {ids[node['id']]}{left}{label(node['label'])}{right}")
    for edge in model["edges"]:
        said = edge["access"] + (f" {edge['detail']}" if edge.get("detail") else "")
        lines.append(f"  {ids[edge['from']]} -->|{label(said)}| {ids[edge['to']]}")
    return "\n".join(lines) + "\n"


def sequence(flow: dict[str, Any]) -> str:
    """Client, then each function the flow passes through, then what it reaches."""
    names: dict[str, str] = {"client": "Client"}
    for step in flow["steps"]:
        if step["step"] == "call":
            for fid in (step["from"], step["to"]):
                names.setdefault(fid, short(fid))
    if flow["handler"]:
        names = {
            "client": "Client",
            flow["handler"]: short(flow["handler"]),
            **{k: v for k, v in names.items() if k not in ("client", flow["handler"])},
        }
    for effect in flow["effects"]:
        names.setdefault(f"{effect['kind']}:{effect['target']}", effect["target"])
    alias = {key: f"p{i}" for i, key in enumerate(names)}
    lines = ["sequenceDiagram"]
    for key, name in names.items():
        lines.append(f"  participant {alias[key]} as {label(name)[1:-1]}")
    handler = flow["handler"]
    if handler:
        lines.append(f"  {alias['client']}->>{alias[handler]}: {label(flow['route'])[1:-1]}")
    for step in flow["steps"]:
        if step["step"] == "call":
            lines.append(
                f"  {alias[step['from']]}->>{alias[step['to']]}: {label(step['call'])[1:-1]}"
            )
            continue
        effect = flow["effects"][step["effect"]]
        target = alias[f"{effect['kind']}:{effect['target']}"]
        said = effect["access"] + (f" {effect['detail']}" if effect.get("detail") else "")
        lines.append(f"  {alias[effect['in']]}->>{target}: {label(said)[1:-1]}")
    if handler:
        lines.append(f"  {alias[handler]}-->>{alias['client']}: response")
    for item in flow["unfollowed"]:
        lines.append(f"  %% not followed: {item['call']} at {item['at']} ({item['why']})")
    return "\n".join(lines) + "\n"


def document(model: dict[str, Any]) -> str:
    """A Markdown page: the map, then each flow, each in a ``mermaid`` block."""
    parts = [f"# {model['app']}: service map\n", "```mermaid\n" + flowchart(model) + "```\n"]
    for flow in model["flows"]:
        parts.append(f"## {flow['route']}\n")
        parts.append("```mermaid\n" + sequence(flow) + "```\n")
    return "\n".join(parts)
