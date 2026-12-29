"""What is made from a model: Mermaid, figure specs with their alt, and the case table."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from opscore.errors import ValidationError

from codemap import cases, figures, render
from codemap.words import MAX_ALT, check_alt, fit


def test_the_flowchart_has_every_node_and_edge_and_quotes_its_labels(
    express: dict[str, Any],
) -> None:
    """Rule: one flowchart line per node and per edge, labels quoted so a ``"`` or a ``{`` in a
    path cannot break the diagram."""
    chart = render.flowchart(express)
    lines = chart.splitlines()
    assert lines[0] == "flowchart LR"
    assert len(lines) == 1 + len(express["nodes"]) + len(express["edges"])
    assert '{{"orders:new"}}' in chart and '[("orders")]' in chart
    assert render.label('say "hi" <b>') == '"say #quot;hi#quot; #lt;b#gt;"'


def test_there_is_one_sequence_diagram_per_flow(express: dict[str, Any]) -> None:
    """Rule: each flow is a sequence from the client to the handler, through each call, to
    what it reaches, and back; what was not followed is a comment in it."""
    page = render.document(express)
    assert page.count("sequenceDiagram") == len(express["flows"])
    created = next(f for f in express["flows"] if f["route"] == "POST /api/orders")
    seq = render.sequence(created)
    assert "->>" in seq and "-->>p0: response" in seq
    assert "%% not followed: notifyWarehouse()" in seq


def test_figures_are_a_graph_then_a_sequence_per_flow_each_with_alt_and_caption(
    express: dict[str, Any], nest: dict[str, Any]
) -> None:
    """Rule: the map is a ``graph`` and each flow a ``sequence-diagram``; every figure has
    an alt of at most 300 characters and a caption; edges name nodes that exist; labels stay
    within 80 characters and participants within 8."""
    for model in (express, nest):
        specs = figures.figures(model)
        assert [s["kind"] for s in specs] == ["graph"] + ["sequence-diagram"] * len(model["flows"])
        for spec in specs:
            assert 0 < len(spec["alt"]) <= MAX_ALT and spec["caption"]
        graph = specs[0]
        ids = {n["id"] for n in graph["nodes"]}
        assert all(e["from"] in ids and e["to"] in ids for e in graph["edges"])
        for spec in specs[1:]:
            assert len(spec["participants"]) <= figures.MAX_PARTICIPANTS
            assert len(set(spec["participants"])) == len(spec["participants"])
            for m in spec.get("messages", []):
                assert m["from"] != m["to"] and len(m["label"]) <= figures.MAX_LABEL
                assert {m["from"], m["to"]} <= set(spec["participants"])


def test_a_long_flow_is_folded_to_fit_and_the_caption_says_so(express: dict[str, Any]) -> None:
    """Rule: a flow with more participants than a figure holds folds the functions after the
    handler, then what it reaches by kind, and says so. Control: a small flow is not folded."""
    specs = {s["title"]: s for s in figures.figures(express)}
    big = specs["POST /api/orders"]
    assert "To fit" in big["caption"]
    small = specs["GET /api/users/:userId"]
    assert "To fit" not in small["caption"]
    assert small["participants"] == ["Client", "getUser", "table users", "table addresses"]


def test_the_map_figure_keeps_the_most_connected_nodes_when_there_are_too_many(
    express: dict[str, Any],
) -> None:
    """Rule: at most 40 nodes, the caption saying how many of how many. Control: under the
    bound nothing is said."""
    model = copy.deepcopy(express)
    assert "nodes are shown" not in figures.map_figure(model)["caption"]
    model["nodes"] += [{"id": f"table:t{i}", "kind": "table", "label": f"t{i}"} for i in range(50)]
    graph = figures.map_figure(model)
    assert len(graph["nodes"]) == figures.MAX_NODES
    assert f"40 of {len(model['nodes'])} nodes are shown" in graph["caption"]


def test_alt_is_checked_every_time_and_never_over_300(express: dict[str, Any]) -> None:
    """Rule: an alt over 300 characters, or empty, is refused; ``fit`` cuts at a word and
    says so with an ellipsis. Control: exactly 300 passes."""
    check_alt("x" * MAX_ALT, "f")
    with pytest.raises(ValidationError, match="301 characters"):
        check_alt("x" * (MAX_ALT + 1), "f")
    with pytest.raises(ValidationError, match="empty"):
        check_alt("  ", "f")
    cut = fit("word " * 100)
    assert len(cut) <= MAX_ALT and cut.endswith("…")
    model = copy.deepcopy(express)
    model["app"] = "a" * 400
    assert len(figures.map_figure(model)["alt"]) <= MAX_ALT


def test_the_model_keeps_a_longer_spoken_description(express: dict[str, Any]) -> None:
    """Rule: the map and every flow carry a description a book can reuse, longer than any
    alt is allowed to be, saying what was not followed."""
    assert len(express["description"]) > MAX_ALT
    assert "could not be named" in express["description"]
    created = next(f for f in express["flows"] if f["route"] == "POST /api/orders")
    assert "repo.insertOrder" not in created["description"]
    assert "createOrder calls insertOrder" in created["description"]
    assert "1 call was not followed" in created["description"]


def test_cases_are_one_positive_and_four_negatives_per_input(express: dict[str, Any]) -> None:
    """Rule: the table has one positive case, then absent, null, wrong-domain and malformed
    for each input, in that order; a path id's absence is a route that does not match."""
    found = cases.find_flow(express, "get-api-orders-id")
    rows = cases.cases(found)
    assert len(rows) == 1 + 4 * len(found["inputs"]) == 9
    assert [r["case"] for r in rows[1:5]] == ["absent", "null", "wrong-domain", "malformed"]
    assert rows[1]["input"] == "path.id" and rows[1]["expected"].startswith("404")
    assert rows[3]["value"] == "an existing id of another kind of record"
    assert rows[7]["input"] == "query.expand" and rows[7]["value"].startswith("a well-formed")
    table = cases.markdown(found, rows)
    assert table.count("\n| ") == 1 + len(rows)


def test_a_flow_is_found_by_its_id_or_its_route_and_otherwise_refused(
    express: dict[str, Any],
) -> None:
    """Rule: a flow is named by id or by route; another name is refused with the list of
    flows. Control: both names find the same flow."""
    assert cases.find_flow(express, "GET /api/orders/:id") == cases.find_flow(
        express, "get-api-orders-id"
    )
    from opscore.errors import NotFoundError

    with pytest.raises(NotFoundError) as refused:
        cases.find_flow(express, "GET /nowhere")
    assert "get-api-orders-id" in (refused.value.detail or "")
