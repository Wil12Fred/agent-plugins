"""A skeleton table of end-to-end cases for one flow: one positive, and for each input the
four negatives (absent, null, an id of another domain, malformed).

It is a skeleton: the expected results say what to confirm, never what the app does, because
the source read here does not say what the app answers.
"""

from __future__ import annotations

import re
from typing import Any

from opscore.errors import NotFoundError

from codemap.words import effect_words


def find_flow(model: dict[str, Any], wanted: str) -> dict[str, Any]:
    for flow in model["flows"]:
        if wanted in (flow["id"], flow["route"]):
            return dict(flow)
    known = ", ".join(f["id"] for f in model["flows"]) or "none"
    raise NotFoundError(f"no flow {wanted!r} in the model", detail=f"its flows: {known}")


def _id_like(name: str) -> bool:
    return bool(re.search(r"(?:^id$|Id$|_id$|ID$)", name))


def cases(flow: dict[str, Any]) -> list[dict[str, str]]:
    reached = ", ".join(sorted({effect_words(e) for e in flow["effects"]})) or "nothing found"
    rows = [
        {
            "case": "positive",
            "input": "all",
            "value": "valid values, of records that exist",
            "expected": "2xx (confirm the status and the body)",
            "reaches": reached,
        }
    ]
    for item in flow["inputs"]:
        name, where = item["name"], item["in"]
        shown = f"{where}.{name}"
        absent = "404, the route does not match" if where == "path" else "4xx (confirm which)"
        wrong = (
            "an existing id of another kind of record"
            if _id_like(name) or where == "path"
            else "a well-formed value outside the allowed set"
        )
        rows += [
            {
                "case": "absent",
                "input": shown,
                "value": "left out",
                "expected": absent,
                "reaches": "none expected",
            },
            {
                "case": "null",
                "input": shown,
                "value": "null" if where == "body" else "empty",
                "expected": "4xx (confirm which)",
                "reaches": "none expected",
            },
            {
                "case": "wrong-domain",
                "input": shown,
                "value": wrong,
                "expected": "404 or 4xx, never another record's data",
                "reaches": "reads only",
            },
            {
                "case": "malformed",
                "input": shown,
                "value": "wrong type or shape",
                "expected": "400 (confirm)",
                "reaches": "none expected",
            },
        ]
    return rows


def markdown(flow: dict[str, Any], rows: list[dict[str, str]]) -> str:
    head = ["#", "case", "input", "value", "expected", "reaches"]
    lines = [
        f"## {flow['route']}",
        "",
        f"Handler at {flow['at']}; inputs found: "
        + (", ".join(f"{i['in']}.{i['name']}" for i in flow["inputs"]) or "none")
        + ".",
        "",
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
    ]
    for n, row in enumerate(rows, 1):
        cells = [str(n), *(row[k].replace("|", "\\|") for k in head[1:])]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
