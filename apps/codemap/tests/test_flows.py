"""Flows: a route's handler followed through the app, as far as it honestly can be."""

from __future__ import annotations

from typing import Any

from conftest import Scan, flow

CHAIN = {
    "app.js": """
const express = require('express');
const app = express();
const db = require('./db');
app.get('/a', one);
function one(req, res) { two(); }
function two() { three(); }
function three() { db('carts').first(); }
""",
    "db.js": "const db = require('knex')({});\nmodule.exports = db;\n",
}


def test_a_flow_follows_calls_across_files_to_the_tables_it_reaches(
    express: dict[str, Any],
) -> None:
    """Rule: the handler is followed through functions of the app, in other files too, and
    each step and effect keeps its file:line. The multi-hop case: route -> service -> its
    helper -> a repository in another file -> two tables."""
    got = flow(express, "GET /api/orders/:id")
    assert [
        (s["from"].split("#")[1], s["to"].split("#")[1])
        for s in got["steps"]
        if s["step"] == "call"
    ] == [
        ("getOrder", "loadOrder"),
        ("loadOrder", "findOrderWithItems"),
    ]
    assert [(e["target"], e["access"], e["at"]) for e in got["effects"]][:2] == [
        ("orders", "read", "src/repo/orders.js:6"),
        ("order_items", "read", "src/repo/orders.js:7"),
    ]


def test_nest_flows_follow_injected_services_and_this_calls(nest: dict[str, Any]) -> None:
    """Rule: ``this.service.m()`` is followed into the class the constructor types it as, and
    ``this.m()`` into the same class."""
    got = flow(nest, "GET /v1/orders/:id")
    assert [s["to"].split("#")[1] for s in got["steps"] if s["step"] == "call"] == [
        "OrdersService.findOne",
        "OrdersService.audit",
    ]
    assert {e["target"] for e in got["effects"]} == {"orders", "auditEntry"}


def test_the_depth_limit_stops_a_flow_and_says_where(scan: Scan) -> None:
    """Rule: a flow goes no deeper than its limit, and the call it did not follow is listed
    with why. Control: one level more reaches the table."""
    short = flow(scan(CHAIN, depth=1), "GET /a")
    assert short["effects"] == []
    assert [(u["call"], u["why"]) for u in short["unfollowed"]] == [
        ("three()", "depth limit (1) reached")
    ]
    deep = flow(scan(CHAIN, depth=2), "GET /a")
    assert [e["target"] for e in deep["effects"]] == ["carts"]
    assert deep["unfollowed"] == []


def test_a_call_the_app_does_not_define_is_listed_not_followed(express: dict[str, Any]) -> None:
    """Rule: a call that is neither the app's nor the language's is listed as not followed,
    with its place; a package's call says it is outside the app. Control: a call on the
    language's own objects (``JSON.stringify``) is not listed."""
    created = flow(express, "POST /api/orders")
    assert [(u["call"], u["at"], u["why"]) for u in created["unfollowed"]] == [
        ("notifyWarehouse()", "src/services/orders.js:29", "not defined in this app")
    ]
    updated = flow(express, "PUT /api/users/:userId")
    assert updated["unfollowed"][0]["why"] == "imported from package bcrypt: outside this app"


def test_a_flow_lists_the_unresolved_places_in_the_functions_it_passed(
    express: dict[str, Any],
) -> None:
    """Rule: what could not be named inside a flow's functions is in that flow too, so the
    flow does not read as complete. Control: a flow with none has none."""
    created = flow(express, "POST /api/orders")
    assert {u["at"] for u in created["unresolved"]} == {
        "src/services/orders.js:28",
        "src/repo/orders.js:16",
    }
    assert flow(express, "GET /api/users/:userId")["unresolved"] == []


def test_an_ambiguous_method_is_not_guessed(scan: Scan) -> None:
    """Rule: ``this.x.save()`` with no type for ``x`` and two methods named ``save`` in the app
    is listed, not followed. Control: when only one exists, it is followed."""
    two = {
        "c.ts": """
@Controller('c')
export class CartController {
  constructor(store) {}
  @Get()
  get() { return this.store.save(); }
}
""",
        "a.ts": "export class A { save() { return 1; } }\n",
        "b.ts": "export class B { save() { return 2; } }\n",
    }
    got = flow(scan(two), "GET /c")
    assert got["unfollowed"][0]["why"] == "2 methods are named save: which one is not known"
    one = flow(scan({k: v for k, v in two.items() if k != "b.ts"}), "GET /c")
    assert one["unfollowed"] == [] and one["steps"][0]["to"] == "a.ts#A.save"


def test_inputs_are_found_in_the_path_query_body_and_a_dto(
    express: dict[str, Any], nest: dict[str, Any]
) -> None:
    """Rule: path params, ``req.query.x``, ``req.body.x`` and destructuring from ``req.body``
    are inputs; in Nest, ``@Param``/``@Query`` names and a ``@Body()`` DTO's fields."""
    assert {(i["in"], i["name"]) for i in flow(express, "GET /api/orders/:id")["inputs"]} == {
        ("path", "id"),
        ("query", "expand"),
    }
    assert {(i["in"], i["name"]) for i in flow(express, "POST /api/orders")["inputs"]} == {
        ("body", "userId"),
        ("body", "items"),
    }
    assert {(i["in"], i["name"]) for i in flow(nest, "POST /v1/orders")["inputs"]} == {
        ("body", "userId"),
        ("body", "couponCode"),
        ("body", "items"),
    }
