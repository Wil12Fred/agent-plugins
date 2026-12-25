"""An app's model: its routes, what each reaches, and the map of all of it.

A flow starts at a route's handler and follows the calls it makes into functions of the same
app, depth first and in source order, to the tables, queues and HTTP calls they reach. It
follows bare calls, ``this.m()``, ``this.prop.m()`` where the property's class is known (or the
method name is unique in the app), and calls on modules imported from the app. Everything else
it meets that looks like the app's own code but cannot be followed goes into ``unfollowed``
with its place and why; calls into packages are listed there too, as outside the app.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore.errors import ValidationError

from codemap.extract import (
    GLOBALS,
    REDIS_CONSUME,
    REDIS_PRODUCE,
    Call,
    Effect,
    FileFacts,
    Function,
    RawRoute,
    Shared,
    Unresolved,
    _depths,
    calls_in,
    first_pass,
    join_path,
    resolve_module,
    second_pass,
    source_files,
)
from codemap.source import Source

MODEL_VERSION = 1
DEFAULT_DEPTH = 6
MAX_MOUNT_HOPS = 8
REDIS_OPS = REDIS_PRODUCE | REDIS_CONSUME


@dataclass
class App:
    root: Path
    name: str
    files: dict[str, FileFacts] = field(default_factory=dict)
    shared: Shared = field(default_factory=Shared)
    functions: dict[str, Function] = field(default_factory=dict)
    unresolved: list[Unresolved] = field(default_factory=list)

    @classmethod
    def scan(cls, root: Path) -> App:
        if not root.is_dir():
            raise ValidationError(f"{root}: not a directory")
        paths = source_files(root)
        if not paths:
            raise ValidationError(
                f"{root}: no .js/.ts source in it (node_modules, dist and build are skipped)"
            )
        app = cls(root, root.resolve().name)
        for path in paths:
            src = Source.read(path, path.relative_to(root).as_posix())
            app.files[src.path] = FileFacts(src, _depths(src.skeleton))
        for facts in app.files.values():
            first_pass(facts, app.shared)
        known = set(app.files)
        for facts in app.files.values():
            second_pass(facts, app.shared, known)
        for facts in app.files.values():
            for fn in facts.functions:
                app.functions[fn.id] = fn
            app.unresolved += facts.unresolved
        return app

    # --- names

    def _module(self, facts: FileFacts, local: str) -> tuple[str | None, str] | None:
        """(app file or None for a package, imported name) for a local import binding."""
        if local not in facts.imports:
            return None
        spec, name = facts.imports[local]
        return resolve_module(spec, facts.src.path, set(self.files)), name

    def _top(self, file: str, name: str) -> Function | None:
        found = [f for f in self.files[file].functions if f.name == name and f.cls is None]
        return found[0] if found else None

    def _by_name(self, name: str, *, method: bool) -> list[Function]:
        return [
            f for f in self.functions.values() if f.name == name and (f.cls is not None) == method
        ]

    def _class_method(self, cls: str, name: str) -> Function | None:
        found = [f for f in self.functions.values() if f.cls == cls and f.name == name]
        return found[0] if found else None

    def resolve(self, facts: FileFacts, fn: Function, call: Call) -> tuple[Function | None, str]:
        """The function a call reaches, or None and why ("" when it is not worth reporting)."""
        if call.form == "bare":
            name = call.parts[0]
            if name in GLOBALS or name in facts.effect_names:
                return None, ""
            own = self._top(facts.src.path, name)
            if own:
                return own, ""
            bound = self._module(facts, name)
            if bound is not None:
                file, imported = bound
                if file is None:
                    return None, f"imported from package {facts.imports[name][0]}: outside this app"
                target = self._top(file, name if imported in ("default", "*") else imported)
                if target is None and imported == "default":
                    exported = self.files[file].exported
                    target = self._top(file, exported) if exported else None
                return (target, "") if target else (None, f"not found in {file}")
            if any(c == name for c in self.files[facts.src.path].classes):
                return None, ""
            return None, "not defined in this app"
        if call.form == "this":
            if fn.cls is None:
                return None, ""
            target = self._class_method(fn.cls, call.parts[0])
            return (target, "") if target else (None, f"no method {call.parts[0]} in {fn.cls}")
        if call.form == "prop":
            prop, name = call.parts
            if fn.cls is not None and (fn.cls, prop) in facts.effect_props:
                return None, ""
            if prop in facts.knex_props or prop in facts.effect_names:
                return None, ""
            typ = facts.prop_types.get((fn.cls or "", prop))
            if typ in ("HttpService", "PrismaService", "PrismaClient", "Knex", "Repository"):
                return None, ""
            if typ and any(f.cls == typ for f in self.functions.values()):
                target = self._class_method(typ, name)
                return (target, "") if target else (None, f"no method {name} in {typ}")
            candidates = self._by_name(name, method=True)
            if len(candidates) == 1:
                return candidates[0], ""
            if typ:
                return None, f"{typ} is not a class of this app"
            if candidates:
                return None, f"{len(candidates)} methods are named {name}: which one is not known"
            return None, "not defined in this app"
        obj, name = call.parts
        if obj in facts.effect_names or obj in GLOBALS or name in REDIS_OPS:
            return None, ""
        bound = self._module(facts, obj)
        if bound is None:
            if obj in {c for f in self.files.values() for c in f.classes}:
                target = self._class_method(obj, name)
                return (target, "") if target else (None, f"no method {name} in {obj}")
            return None, ""  # a method of a value: arrays, strings, req and res
        file, _imported = bound
        if file is None:
            return None, f"imported from package {facts.imports[obj][0]}: outside this app"
        target = self._top(file, name) or next(
            (f for f in self.files[file].functions if f.name == name), None
        )
        return (target, "") if target else (None, f"{name} not found in {file}")

    # --- routes

    def routes(self) -> list[RawRoute]:
        out: list[RawRoute] = []
        for facts in self.files.values():
            for route in facts.routes:
                if route.framework == "nest":
                    out.append(route)
                    continue
                for prefix in self._prefixes(facts.src.path, route.router, 0):
                    path = (
                        join_path(prefix, route.path)
                        if prefix != "{?}"
                        else "{?}" + join_path(route.path)
                    )
                    out.append(
                        RawRoute(
                            route.framework,
                            route.method,
                            path,
                            route.file,
                            route.at,
                            route.offset,
                            router=route.router,
                            handler=self._express_handler(facts, route),
                            handler_ref=route.handler_ref,
                            middleware=route.middleware,
                        )
                    )
        out.sort(key=lambda r: (r.path, r.method))
        return out

    def _mounted_child(self, facts: FileFacts, child: str) -> tuple[str, str] | None:
        if child.startswith("require:"):
            file = resolve_module(child.split(":", 1)[1], facts.src.path, set(self.files))
            return (file, self._router_of(file)) if file else None
        if child in facts.routers:
            return facts.src.path, child
        bound = self._module(facts, child)
        if bound and bound[0]:
            return bound[0], self._router_of(bound[0])
        return None

    def _router_of(self, file: str) -> str:
        facts = self.files[file]
        if facts.exported and facts.exported in facts.routers:
            return facts.exported
        return sorted(facts.routers)[0] if facts.routers else ""

    def _prefixes(self, file: str, router: str, hops: int) -> list[str]:
        facts = self.files[file]
        if router in facts.apps:
            return [""]
        found: list[str] = []
        for parent in self.files.values():
            for mount in parent.mounts:
                if self._mounted_child(parent, mount.child) != (file, router):
                    continue
                if hops >= MAX_MOUNT_HOPS:
                    found.append("{?}")
                    continue
                for above in self._prefixes(parent.src.path, mount.parent, hops + 1):
                    found.append(
                        "{?}" if "{?}" in (above, mount.prefix) else join_path(above, mount.prefix)
                    )
        return found or [""]

    def _express_handler(self, facts: FileFacts, route: RawRoute) -> str | None:
        ref = route.handler_ref
        if ref.startswith("fn:"):
            return ref[3:]
        parts = ref.split(".")
        if len(parts) == 1:
            target, _ = self.resolve(
                facts, _module_fn(facts), Call("bare", (parts[0],), route.at, route.offset)
            )
        elif len(parts) == 2:
            target, _ = self.resolve(
                facts,
                _module_fn(facts),
                Call("member", (parts[0], parts[1]), route.at, route.offset),
            )
        else:
            target = None
        if target is None:
            self.unresolved.append(
                Unresolved("handler", route.at, "route handler is not a function of this app", ref)
            )
        return target.id if target else None

    # --- flows

    def flow(self, route: RawRoute, depth: int) -> dict[str, Any]:
        steps: list[dict[str, Any]] = []
        effects: list[dict[str, Any]] = []
        unfollowed: list[dict[str, Any]] = []
        unresolved: list[dict[str, str]] = []
        seen: set[str] = set()

        def visit(fid: str, level: int) -> None:
            seen.add(fid)
            fn = self.functions[fid]
            facts = self.files[fn.file]
            for item in facts.unresolved:
                if fn.body[0] <= item.offset < fn.body[1] and item.shown() not in unresolved:
                    unresolved.append(item.shown())
            own = [e for e in facts.effects if e.owner == fid]
            events: list[tuple[int, Call | Effect]] = [(e.offset, e) for e in own]
            events += [(c.offset, c) for c in calls_in(facts, fn)]
            events.sort(key=lambda pair: pair[0])
            for _offset, event in events:
                if isinstance(event, Effect):
                    effects.append(_effect_json(event, fid))
                    steps.append(
                        {"step": "effect", "in": fid, "effect": len(effects) - 1, "at": event.at}
                    )
                    continue
                target, why = self.resolve(facts, fn, event)
                written = _written(event)
                if target is None:
                    if why:
                        unfollowed.append({"call": written, "in": fid, "at": event.at, "why": why})
                    continue
                if target.id == fid:
                    continue
                if level + 1 > depth:
                    unfollowed.append(
                        {
                            "call": written,
                            "in": fid,
                            "at": event.at,
                            "why": f"depth limit ({depth}) reached",
                        }
                    )
                    continue
                steps.append(
                    {"step": "call", "from": fid, "to": target.id, "call": written, "at": event.at}
                )
                if target.id not in seen:
                    visit(target.id, level + 1)

        if route.handler:
            visit(route.handler, 0)
        else:
            unfollowed.append(
                {
                    "call": route.handler_ref,
                    "in": "",
                    "at": route.at,
                    "why": "route handler is not a function of this app",
                }
            )
        return {
            "id": flow_id(route.method, route.path),
            "route": f"{route.method} {route.path}",
            "method": route.method,
            "path": route.path,
            "framework": route.framework,
            "at": route.at,
            "handler": route.handler,
            "middleware": list(route.middleware),
            "depth_limit": depth,
            "steps": steps,
            "effects": effects,
            "unfollowed": unfollowed,
            "unresolved": unresolved,
            "inputs": self._inputs(route),
        }

    def _inputs(self, route: RawRoute) -> list[dict[str, str]]:
        found: dict[tuple[str, str], str] = {}
        for name in re.findall(r":(\w+)", route.path):
            found[("path", name)] = route.at
        if route.handler and route.handler in self.functions:
            fn = self.functions[route.handler]
            facts = self.files[fn.file]
            if route.framework == "nest":
                _nest_inputs(self, facts, fn, found)
            else:
                _express_inputs(facts, fn, found)
        return [{"name": name, "in": where, "at": at} for (where, name), at in found.items()]

    def model(self, depth: int = DEFAULT_DEPTH) -> dict[str, Any]:
        routes = self.routes()
        flows = [self.flow(route, depth) for route in routes]
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        reached: set[tuple[str, int]] = set()

        def node(nid: str, kind: str, label: str) -> str:
            nodes.setdefault(nid, {"id": nid, "kind": kind, "label": label})
            return nid

        for flow, route in zip(flows, routes, strict=True):
            source = node(f"route:{flow['route']}", "route", flow["route"])
            nodes[source]["at"] = route.at
            for effect in flow["effects"]:
                target = node(_node_id(effect), effect["kind"], effect["target"])
                edge = {
                    "from": source,
                    "to": target,
                    "access": effect["access"],
                    "via": effect["via"],
                    "at": effect["at"],
                    "in": effect["in"],
                }
                if effect.get("detail"):
                    edge["detail"] = effect["detail"]
                if edge not in edges:
                    edges.append(edge)
                reached.add((effect["at"], effect["offset"]))
        for facts in self.files.values():
            for effect in facts.effects:
                if (effect.at, effect.offset) in reached:
                    continue
                where = effect.owner or facts.src.path
                label = self.functions[where].name if effect.owner else facts.src.path
                if effect.owner and self.functions[where].cls:
                    label = f"{self.functions[where].cls}.{label}"
                source = node(f"code:{where}", "code", label)
                data = _effect_json(effect, where)
                target = node(_node_id(data), effect.kind, effect.target)
                edge = {
                    "from": source,
                    "to": target,
                    "access": effect.access,
                    "via": effect.via,
                    "at": effect.at,
                    "in": where,
                }
                if effect.detail:
                    edge["detail"] = effect.detail
                edges.append(edge)
        for flow in flows:
            for effect in flow["effects"]:
                effect.pop("offset", None)
        model: dict[str, Any] = {
            "codemap": MODEL_VERSION,
            "app": self.name,
            "files": len(self.files),
            "nodes": sorted(nodes.values(), key=lambda n: (n["kind"], n["id"])),
            "edges": edges,
            "flows": flows,
            "unresolved": [u.shown() for u in sorted(self.unresolved, key=lambda u: u.at)],
            "functions": {f.id: f.at for f in self.functions.values()},
        }
        from codemap.words import describe_flow, describe_map

        model["description"] = describe_map(model)
        for flow in flows:
            flow["description"] = describe_flow(flow, model)
        return model


def _module_fn(facts: FileFacts) -> Function:
    """A stand-in for module scope, to resolve a name written at the top of a file."""
    end = len(facts.src.skeleton)
    return Function(
        f"{facts.src.path}#<module>",
        "<module>",
        None,
        facts.src.path,
        facts.src.at(0),
        0,
        (0, 0),
        (0, end),
    )


def _written(call: Call) -> str:
    if call.form == "this":
        return f"this.{call.parts[0]}()"
    if call.form == "prop":
        return f"this.{call.parts[0]}.{call.parts[1]}()"
    return ".".join(call.parts) + "()"


def _effect_json(effect: Effect, fid: str) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": effect.kind,
        "target": effect.target,
        "access": effect.access,
        "via": effect.via,
        "at": effect.at,
        "in": fid,
        "offset": effect.offset,
    }
    if effect.detail:
        data["detail"] = effect.detail
    return data


def _node_id(effect: dict[str, Any]) -> str:
    return f"{effect['kind']}:{effect['target']}"


def flow_id(method: str, path: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", f"{method} {path}".lower()).strip("-")
    return slug or method.lower()


_REQ_DOT = r"\b{req}\.(?P<where>params|query|body)\.(?P<name>[A-Za-z_$][\w$]*)"
_REQ_IDX = r"\b{req}\.(?P<where>params|query|body)\s*\[\s*['\"](?P<name>[^'\"]+)['\"]"
_REQ_DESTRUCT = r"\{{(?P<names>[^{{}}]*)\}}\s*=\s*{req}\.(?P<where>params|query|body)\b"


def _express_inputs(facts: FileFacts, fn: Function, found: dict[tuple[str, str], str]) -> None:
    src = facts.src
    params = src.skeleton[fn.params[0] : fn.params[1]]
    first = re.match(r"\s*\(?\s*([A-Za-z_$][\w$]*)", params)
    req = re.escape(first.group(1)) if first else "req"
    body = src.code[fn.body[0] : fn.body[1]]
    where_map = {"params": "path", "query": "query", "body": "body"}
    for pattern in (_REQ_DOT, _REQ_IDX):
        for m in re.finditer(pattern.format(req=req), body):
            found.setdefault(
                (where_map[m.group("where")], m.group("name")), src.at(fn.body[0] + m.start())
            )
    for m in re.finditer(_REQ_DESTRUCT.format(req=req), body):
        for part in m.group("names").split(","):
            name = part.split(":")[0].split("=")[0].strip()
            if name and not name.startswith("..."):
                found.setdefault(
                    (where_map[m.group("where")], name), src.at(fn.body[0] + m.start())
                )


_NEST_PARAM = re.compile(
    r"@(?P<deco>Param|Query|Body)\s*\(\s*(?:['\"](?P<name>[^'\"]+)['\"])?\s*\)\s*"
    r"(?P<var>[A-Za-z_$][\w$]*)\s*[?]?\s*:\s*(?P<type>[A-Za-z_$][\w$]*)"
)


def _nest_inputs(
    app: App, facts: FileFacts, fn: Function, found: dict[tuple[str, str], str]
) -> None:
    src = facts.src
    params = src.code[fn.params[0] : fn.params[1]]
    where_map = {"Param": "path", "Query": "query", "Body": "body"}
    for m in _NEST_PARAM.finditer(params):
        at = src.at(fn.params[0] + m.start())
        where = where_map[m.group("deco")]
        if m.group("name"):
            found.setdefault((where, m.group("name")), at)
            continue
        fields = _dto_fields(app, m.group("type"))
        if fields:
            for name in fields:
                found.setdefault((where, name), at)
        else:
            found.setdefault((where, m.group("var")), at)


def _dto_fields(app: App, cls: str) -> list[str]:
    for facts in app.files.values():
        if cls in facts.classes:
            a, b = facts.classes[cls]
            level = facts.depth[a] + 1
            names = []
            for m in re.finditer(
                r"(?m)^[ \t]*(?:readonly\s+)?(?P<name>[A-Za-z_$][\w$]*)[?!]?\s*:",
                facts.src.skeleton[a:b],
            ):
                if facts.depth[a + m.start("name")] == level:
                    names.append(m.group("name"))
            return names
    return []
