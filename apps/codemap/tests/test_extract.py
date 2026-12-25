"""What is extracted from each kind of source, and what is left unresolved rather than guessed."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from conftest import Scan, effects, flow

ROUTES_OF_EXPRESS = {
    "DELETE /api/orders/:id",
    "GET /api/orders/:id",
    "POST /api/orders",
    "GET /api/users/:userId",
    "PUT /api/users/:userId",
    "GET /health",
    "GET {?}/stats",
}


def test_express_routes_carry_the_prefixes_they_are_mounted_under(express: dict[str, Any]) -> None:
    """Rule: a router's routes are prefixed by the ``app.use`` that mounts it, across files;
    a prefix that is computed shows as ``{?}`` and is listed, never invented. Control: the
    route in a comment, the one in a string and the one in node_modules are not routes."""
    routes = {f["route"] for f in express["flows"]}
    assert routes == ROUTES_OF_EXPRESS
    mount = [u for u in express["unresolved"] if u["kind"] == "mount"]
    assert mount == [
        {
            "kind": "mount",
            "at": "src/app.js:11",
            "why": "mount prefix is computed",
            "text": "process.env.ADMIN_PREFIX",
        }
    ]


def test_a_route_whose_path_is_computed_is_unresolved_not_a_route(express: dict[str, Any]) -> None:
    """Rule: ``router.get(`/${x}`)`` gives no route; it is kept as unresolved with its line."""
    found = [u for u in express["unresolved"] if u["kind"] == "route"]
    assert [(u["at"], u["why"]) for u in found] == [
        ("src/routes/orders.js:17", "route path is computed")
    ]
    assert not any("EXTRA" in f["route"] for f in express["flows"])


def test_a_dependency_directory_is_never_read(scan: Scan) -> None:
    """Rule: node_modules, dist and build are not the app. Control: the same file elsewhere is."""
    route = "const express = require('express');\nconst app = express();\napp.get('/x', h);\n"
    model = scan(
        {"node_modules/lib/index.js": route, "dist/index.js": route, "src/index.js": route}
    )
    assert [f["route"] for f in model["flows"]] == ["GET /x"]
    assert all(f["at"].startswith("src/") for f in model["flows"])


def test_nest_routes_join_the_global_prefix_the_controller_and_the_method(
    nest: dict[str, Any],
) -> None:
    """Rule: ``setGlobalPrefix``, ``@Controller('x')`` and ``@Get('y')`` make ``/prefix/x/y``,
    and the handler is the decorated method."""
    assert {f["route"]: f["handler"] for f in nest["flows"]} == {
        "GET /v1/orders/:id": "src/orders/orders.controller.ts#OrdersController.findOne",
        "GET /v1/orders": "src/orders/orders.controller.ts#OrdersController.list",
        "POST /v1/orders": "src/orders/orders.controller.ts#OrdersController.create",
    }


def test_raw_sql_names_its_tables_read_and_written(scan: Scan) -> None:
    """Rule: FROM and JOIN read, INSERT INTO, UPDATE and DELETE FROM write; ON CONFLICT ...
    DO UPDATE SET names no table. Control: a sentence that starts with "update" is not SQL."""
    model = scan(
        {
            "q.js": """
function a() {
  q("SELECT * FROM carts c JOIN cart_lines l ON l.cart_id = c.id");
  q(`INSERT INTO carts (id) VALUES ($1) ON CONFLICT (id) DO UPDATE SET id = $1`);
  q('UPDATE carts SET total = 0'); q('DELETE FROM cart_lines WHERE id = 1');
  log('update from the server failed');
}
"""
        }
    )
    assert effects(model, "table") == [
        ("table", "cart_lines", "read"),
        ("table", "cart_lines", "write"),
        ("table", "carts", "read"),
        ("table", "carts", "write"),
    ]


def test_a_computed_table_name_is_unresolved_with_its_line(express: dict[str, Any]) -> None:
    """Rule: a table spelled by ``${}`` or by concatenation is never guessed: it is listed with
    file:line. Control: the literal tables of the same statement are still read."""
    tables = [(u["at"], u["text"]) for u in express["unresolved"] if u["kind"] == "table"]
    assert ("src/repo/orders.js:16", "INSERT INTO order_archive_${month}") in tables
    assert ("src/routes/admin.js:9", "FROM <concatenated>") in tables
    assert ("src/routes/admin.js:8", "table") in tables
    assert ("table", "orders", "read") in effects(express, "table")
    assert not any("archive" in e[1] for e in effects(express))


def test_knex_marks_read_write_and_unknown_by_the_chain(scan: Scan) -> None:
    """Rule: a knex call is a write when its chain inserts, updates or deletes, a read when it
    selects or filters, and ``unknown`` when it shows neither; ``.into``/``.from`` name the
    table too. A knex instance is known from its own file across an import."""
    model = scan(
        {
            "db.js": "const db = require('knex')({});\nmodule.exports = db;\n",
            "r.js": """
const db = require('./db');
function f() {
  db('carts').where({ id: 1 }).first();
  db('cart_lines').insert({});
  db.into('wishlists').insert({});
  db.select('id').from('coupons');
  db('tags');
}
""",
        }
    )
    assert effects(model, "table") == [
        ("table", "cart_lines", "write"),
        ("table", "carts", "read"),
        ("table", "coupons", "read"),
        ("table", "tags", "unknown"),
        ("table", "wishlists", "write"),
    ]


def test_an_unrelated_call_with_a_string_is_not_a_table(scan: Scan) -> None:
    """Rule: only a knex instance's call names a table. Control for the test above: the same
    shape on another function finds nothing."""
    model = scan({"r.js": "function f() { translate('carts').where({}).first(); }\n"})
    assert effects(model) == []


def test_typeorm_entities_and_repositories_name_tables(nest: dict[str, Any]) -> None:
    """Rule: ``@Entity('t')`` names the table a repository of it reads or writes; an
    ``@Entity()`` without a name is unresolved, because its table comes from a naming
    strategy codemap does not read."""
    assert ("table", "orders", "read") in effects(nest)
    assert ("table", "orders", "write") in effects(nest)
    unnamed = [u for u in nest["unresolved"] if "Note" in u["why"]]
    assert unnamed and unnamed[0]["at"] == "src/orders/orders.service.ts:28"


def test_sequelize_models_use_their_table_name(express: dict[str, Any]) -> None:
    """Rule: ``define('M', ..., { tableName: 't' })`` is table ``t``, ``define('t')`` alone is
    ``t``; a model imported from another file is the same table."""
    users = flow(express, "GET /api/users/:userId")
    assert {(e["target"], e["access"]) for e in users["effects"]} == {
        ("users", "read"),
        ("addresses", "read"),
    }
    assert [e["access"] for e in flow(express, "PUT /api/users/:userId")["effects"]] == ["write"]


def test_prisma_model_calls_name_the_model(nest: dict[str, Any]) -> None:
    """Rule: ``this.prisma.<model>.<op>`` uses ``<model>``, a write for ``create``."""
    assert ("table", "auditEntry", "write") in effects(nest)


def test_redis_and_bull_queues_are_produced_and_consumed(express: dict[str, Any]) -> None:
    """Rule: lpush/rpush/publish and Bull's ``add`` produce; brpop/lpop/subscribe, a Worker
    and a Processor consume; a queue name that is computed is unresolved."""
    assert effects(express, "queue") == [
        ("queue", "emails", "consume"),
        ("queue", "emails", "produce"),
        ("queue", "orders:new", "consume"),
        ("queue", "orders:new", "produce"),
        ("queue", "stock-events", "consume"),
    ]
    assert any(u["kind"] == "queue" and u["at"] == "src/queues.js:7" for u in express["unresolved"])


def test_nest_queues_are_known_by_injection_and_processor(nest: dict[str, Any]) -> None:
    """Rule: ``@InjectQueue('x')`` makes ``this.q.add`` produce to ``x``; ``@Processor('x')``
    consumes it, outside any route."""
    assert effects(nest, "queue") == [
        ("queue", "invoices", "consume"),
        ("queue", "invoices", "produce"),
    ]


def test_outbound_http_keeps_the_host_or_the_path(
    express: dict[str, Any], nest: dict[str, Any]
) -> None:
    """Rule: a literal URL gives its host and path; an axios instance's baseURL is joined to
    its path; a template whose host is computed keeps its path and is listed as unresolved; a
    URL in a variable is unresolved and is not a node."""
    calls = {(e["to"], e["access"], e.get("detail")) for e in express["edges"] + nest["edges"]}
    assert ("http:payments.example.com", "POST", "/v1/charges") in calls
    assert ("http:ledger.example.net", "POST", "/entries") in calls
    assert ("http:tax.example.org", "POST", "/v2/quotes") in calls
    assert ("http:{process.env.SHIPPING_URL}", "GET", "/tracking/{order.id}") in calls
    http = [
        (u["at"], u["why"])
        for u in express["unresolved"] + nest["unresolved"]
        if u["kind"] == "http"
    ]
    assert ("src/services/orders.js:28", "URL is computed") in http
    assert ("src/orders/orders.service.ts:36", "URL is computed") in http
    assert ("src/services/orders.js:16", "host is computed; the path is kept") in http


def test_fetch_and_got_take_their_method_from_options(scan: Scan) -> None:
    """Rule: ``fetch``'s method is its ``method:`` option, GET when none is given (the
    standard's own default). Control: a ``got.post`` is a POST."""
    model = scan(
        {
            "h.js": """
function f() {
  fetch('https://a.example.com/x', { method: 'PUT' });
  fetch('https://a.example.com/y');
  got.post('https://b.example.com/z');
}
"""
        }
    )
    assert sorted((e["to"], e["access"], e["detail"]) for e in model["edges"]) == [
        ("http:a.example.com", "GET", "/y"),
        ("http:a.example.com", "PUT", "/x"),
        ("http:b.example.com", "POST", "/z"),
    ]


def _token(edge: dict[str, Any]) -> str:
    """What the line an edge points at must say: its operation, path or target."""
    detail = edge.get("detail") or ""
    if edge["to"].startswith("http:"):
        return detail.rstrip("/").split("/")[-1].strip("{}")
    if detail:
        return detail.split(".")[-1].split()[-1]
    return str(edge["to"].split(":", 1)[1])


def test_every_edge_carries_a_file_and_line_that_shows_it(
    express: dict[str, Any], nest: dict[str, Any]
) -> None:
    """Rule: every edge says ``file:line``, and that line of that file is where the use is.
    Control: the line before it is not, so the check can fail."""
    from conftest import EXPRESS, NEST

    checked = 0
    for model, root in ((express, EXPRESS), (nest, NEST)):
        for edge in model["edges"]:
            file, line = edge["at"].rsplit(":", 1)
            assert re.fullmatch(r"\d+", line), edge
            lines = (Path(root) / file).read_text().splitlines()
            assert _token(edge) in lines[int(line) - 1], (edge, lines[int(line) - 1])
            checked += 1
    assert checked == len(express["edges"]) + len(nest["edges"]) > 20
    sql = next(e for e in express["edges"] if e.get("detail") == "JOIN order_items")
    file, line = sql["at"].rsplit(":", 1)
    before = (Path(EXPRESS) / file).read_text().splitlines()[int(line) - 2]
    assert _token(sql) not in before
