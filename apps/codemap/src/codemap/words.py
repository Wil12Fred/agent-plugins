"""The model in words: a spoken description of the map and of each flow, for a reader who
does not see the figure, and the short ``alt`` a figure carries.

``alt`` is held to :data:`MAX_ALT` characters and checked every time a figure is made; the
longer description stays in the model, where a book can take it.
"""

from __future__ import annotations

from typing import Any

from opscore.errors import ValidationError

MAX_ALT = 300

_DOES = {
    "read": "reads", "write": "writes", "unknown": "uses", "produce": "puts work on",
    "consume": "takes work from",
}  # fmt: skip
_KIND = {"table": "the table", "queue": "the queue", "http": "the service at"}


def short(fid: str | None) -> str:
    """A function id as a reader would say it: ``Class.method`` or ``name``."""
    if not fid:
        return "module code"
    name = fid.split("#", 1)[-1].split("@", 1)[0]
    if name == "handler":
        return "its inline handler"
    return name


def _listed(items: list[str], most: int = 6) -> str:
    if len(items) > most:
        items = [*items[:most], f"{len(items) - most} more"]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def effect_words(effect: dict[str, Any]) -> str:
    access = effect["access"]
    if effect["kind"] == "http":
        detail = effect.get("detail") or ""
        return f"calls {access} {effect['target']}{detail}".replace("  ", " ")
    return f"{_DOES.get(access, 'uses')} {_KIND[effect['kind']]} {effect['target']}"


def describe_map(model: dict[str, Any]) -> str:
    nodes = model["nodes"]
    kinds = {
        k: [n["label"] for n in nodes if n["kind"] == k]
        for k in ("route", "table", "queue", "http", "code")
    }
    said = [
        f"The app {model['app']} has {_count(len(kinds['route']), 'route', 'routes')}, "
        f"{_count(len(kinds['table']), 'table', 'tables')}, "
        f"{_count(len(kinds['queue']), 'queue', 'queues')} and "
        f"{_count(len(kinds['http']), 'outside service', 'outside services')} in its source."
    ]
    for flow in model["flows"]:
        reached = sorted({effect_words(e) for e in flow["effects"]})
        if reached:
            said.append(f"{flow['route']} {_listed(reached)}.")
        else:
            said.append(
                f"{flow['route']} reaches no table, queue or outside service that was found."
            )
    if kinds["code"]:
        said.append(
            f"Code outside any route, in {_listed(sorted(kinds['code']))}, also uses what it names."
        )
    if model["unresolved"]:
        said.append(
            f"{_count(len(model['unresolved']), 'place', 'places')} could not be named from the "
            "source, such as a computed table or URL, and are listed, not guessed."
        )
    return " ".join(said)


def describe_flow(flow: dict[str, Any], model: dict[str, Any]) -> str:
    del model
    said = [f"{flow['route']}, handled by {short(flow['handler'])}."]
    for step in flow["steps"]:
        if step["step"] == "call":
            said.append(f"{short(step['from'])} calls {short(step['to'])}.")
        else:
            effect = flow["effects"][step["effect"]]
            said.append(f"{short(effect['in'])} {effect_words(effect)}.")
    if not flow["effects"]:
        said.append("It reaches no table, queue or outside service that was found.")
    if flow["unfollowed"]:
        said.append(f"{_count(len(flow['unfollowed']), 'call was', 'calls were')} not followed.")
    return " ".join(said)


def fit(text: str, most: int = MAX_ALT) -> str:
    """``text`` cut at a word to at most ``most`` characters, an ellipsis saying so."""
    text = " ".join(text.split())
    if len(text) <= most:
        return text
    cut = text[: most - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def check_alt(alt: Any, label: str) -> str:
    """Refuse an ``alt`` that is not text, is empty or is longer than :data:`MAX_ALT`."""
    if not isinstance(alt, str) or not alt.strip():
        raise ValidationError(f"{label}: alt is empty")
    if len(alt) > MAX_ALT:
        raise ValidationError(f"{label}: alt is {len(alt)} characters; at most {MAX_ALT}")
    return alt
