"""What one app's files say: functions, calls, routes, tables, queues and HTTP calls.

Every pattern runs over a file's skeleton (``source.Source``), so nothing in a comment or a
string matches, and every literal is read back from the offset of its quote. What a pattern
finds but cannot name, a computed table or URL, is an :class:`Unresolved` with its place, and
never a guess.

Two passes over the app: the first finds the names that mean something across files (a
TypeORM entity's table, a Sequelize model, a knex instance, a Bull queue), the second reads
each file's uses with those names known.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from codemap.source import Literal, Source, template_text

ID = r"[A-Za-z_$][\w$]*"
LIT = r"(?P<q>['\"`])[^'\"`\n]*['\"`]"  # a literal in the skeleton: its quotes and blanks
NOT_AFTER = r"(?<![\w$.])"

EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
SKIPPED_DIRS = {"node_modules", "dist", "build", "coverage", ".git", ".next", "out"}

KEYWORDS = {
    "if", "for", "while", "switch", "catch", "function", "return", "typeof", "new", "await",
    "with", "do", "else", "try", "finally", "throw", "delete", "void", "yield", "in", "of",
    "case", "super", "import", "export", "class", "constructor", "async", "require",
    "static",
}  # fmt: skip

#: Calls that are the language's or the runtime's, never followed and never reported.
GLOBALS = {
    "parseInt", "parseFloat", "isNaN", "isFinite", "String", "Number", "Boolean", "Array",
    "Object", "Date", "Error", "TypeError", "RangeError", "Promise", "JSON", "Math", "Symbol",
    "Map", "Set", "RegExp", "BigInt", "setTimeout", "setInterval", "clearTimeout",
    "clearInterval", "setImmediate", "encodeURIComponent", "decodeURIComponent", "encodeURI",
    "decodeURI", "structuredClone", "queueMicrotask", "console", "process", "Buffer", "res",
    "req", "next", "fetch", "axios", "got", "express", "Router", "Queue", "Worker", "knex",
    "Knex", "describe", "it", "expect", "test", "Controller", "Get", "Post", "Put", "Patch",
    "Delete", "Param", "Query", "Body", "Injectable", "Entity", "Column", "Module",
    "InjectRepository", "InjectQueue", "Processor", "Process", "PrimaryGeneratedColumn",
    "PrimaryColumn", "ManyToOne", "OneToMany", "JoinColumn", "UseGuards", "Inject",
}  # fmt: skip

READ_OPS = {
    # TypeORM, Sequelize, Prisma, knex: what each calls a read
    "find", "findOne", "findBy", "findOneBy", "findAndCount", "findOneOrFail", "count",
    "exist", "exists", "findAll", "findByPk", "findAndCountAll", "max", "min", "sum",
    "findMany", "findUnique", "findUniqueOrThrow", "findFirst", "findFirstOrThrow",
    "aggregate", "groupBy", "select", "first", "pluck", "where", "whereIn", "orderBy",
    "limit", "avg",
}  # fmt: skip
WRITE_OPS = {
    "save", "insert", "update", "delete", "remove", "softDelete", "upsert", "increment",
    "decrement", "create", "bulkCreate", "destroy", "findOrCreate", "createMany",
    "updateMany", "deleteMany", "del", "truncate", "merge", "restore",
}  # fmt: skip
REDIS_PRODUCE = {"lpush", "rpush", "publish"}
REDIS_CONSUME = {"lpop", "rpop", "brpop", "blpop", "subscribe"}


@dataclass
class Function:
    """A named function, method or arrow function, and the span of its body."""

    id: str
    name: str
    cls: str | None
    file: str
    at: str
    decl: int
    params: tuple[int, int]
    body: tuple[int, int]


@dataclass
class Effect:
    """A table read or written, a queue fed or drained, an HTTP call made."""

    kind: str  # table | queue | http
    target: str
    access: str  # read | write | unknown | produce | consume | GET | POST ...
    via: str
    at: str
    file: str
    offset: int
    owner: str | None = None
    detail: str = ""


@dataclass
class Unresolved:
    """Something found whose name the source does not give: kept with its place, not guessed."""

    kind: str
    at: str
    why: str
    text: str
    offset: int = -1

    def shown(self) -> dict[str, str]:
        return {"kind": self.kind, "at": self.at, "why": self.why, "text": self.text}


@dataclass
class Call:
    form: str  # bare | this | prop | member
    parts: tuple[str, ...]
    at: str
    offset: int


@dataclass
class RawRoute:
    framework: str
    method: str
    path: str
    file: str
    at: str
    offset: int
    router: str = ""  # Express: the router or app variable
    prefix: str = ""  # Nest: the controller's path
    handler: str | None = None  # a function id, once known
    handler_ref: str = ""  # Express: the handler as written
    middleware: tuple[str, ...] = ()


@dataclass
class Mount:
    file: str
    parent: str
    prefix: str
    child: str  # a local name, or "require:<spec>"
    at: str


@dataclass
class FileFacts:
    src: Source
    depth: list[int]
    functions: list[Function] = field(default_factory=list)
    classes: dict[str, tuple[int, int]] = field(default_factory=dict)
    imports: dict[str, tuple[str, str]] = field(default_factory=dict)
    routers: set[str] = field(default_factory=set)
    apps: set[str] = field(default_factory=set)
    exported: str | None = None
    routes: list[RawRoute] = field(default_factory=list)
    mounts: list[Mount] = field(default_factory=list)
    effects: list[Effect] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    prop_types: dict[tuple[str, str], str] = field(default_factory=dict)
    knex_vars: set[str] = field(default_factory=set)
    knex_props: set[str] = field(default_factory=set)
    effect_names: set[str] = field(default_factory=set)
    effect_props: set[tuple[str, str]] = field(default_factory=set)


@dataclass
class Shared:
    """What the first pass learnt that the second needs, across files."""

    entities: dict[str, str | None] = field(default_factory=dict)  # class -> table
    models: dict[str, str] = field(default_factory=dict)  # Sequelize variable -> table
    queues: dict[str, str] = field(default_factory=dict)  # Bull variable -> queue name
    knex_files: set[str] = field(default_factory=set)
    global_prefix: str = ""


def source_files(root: Path) -> list[Path]:
    """The JS/TS files of an app, dependencies and build output left out, in a stable order."""
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in SKIPPED_DIRS for part in rel.parts[:-1]):
            continue
        if path.is_file() and path.suffix in EXTENSIONS and not path.name.endswith(".d.ts"):
            found.append(path)
    return found


def _depths(skel: str) -> list[int]:
    out = [0] * (len(skel) + 1)
    depth = 0
    for i, ch in enumerate(skel):
        out[i] = depth
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
    out[len(skel)] = depth
    return out


def _lit(src: Source, m: re.Match[str], group: str = "q") -> Literal | None:
    return src.literal_at(m.start(group)) if m.group(group) else None


def _args(src: Source, open_paren: int) -> list[tuple[int, int]]:
    """The spans of a call's arguments, split at its own commas."""
    end = src.close(open_paren) - 1
    spans: list[tuple[int, int]] = []
    depth, start = 0, open_paren + 1
    for i in range(open_paren + 1, end):
        ch = src.skeleton[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            spans.append((start, i))
            start = i + 1
    if src.skeleton[start:end].strip():
        spans.append((start, end))
    return spans


def _text(src: Source, span: tuple[int, int]) -> str:
    return " ".join(src.code[span[0] : span[1]].split())


def _arg_literal(src: Source, span: tuple[int, int]) -> Literal | None:
    """The argument, when it is one literal and nothing else."""
    lit = src.literal_at(span[0])
    if lit is None or src.skeleton[lit.end : span[1]].strip():
        return None
    return lit


# --------------------------------------------------------------------------- pass 1


_FUNC = re.compile(rf"\bfunction\s*\*?\s*(?P<name>{ID})\s*\(")
_ARROW = re.compile(
    rf"\b(?:const|let|var)\s+(?P<name>{ID})\s*(?::[^=;]+)?=\s*(?:async\s+)?"
    rf"(?:function\b\s*\*?\s*(?:{ID})?\s*)?\("
)
_ARROW1 = re.compile(rf"\b(?:const|let|var)\s+(?P<name>{ID})\s*=\s*(?:async\s+)?{ID}\s*=>")
_PROP_FN = re.compile(
    rf"{NOT_AFTER}(?P<name>{ID})\s*[:=]\s*(?:async\s+)?(?:function\b\s*(?:{ID})?\s*)?\("
)
_METHOD = re.compile(
    r"(?m)(?:^|(?<=[{;}]))[ \t]*"
    r"(?:(?:public|private|protected|static|async|override|readonly|get|set)\s+)*"
    rf"(?P<name>#?{ID})\s*(?:<[^<>()]*>)?\s*\("
)
_CLASS = re.compile(rf"\bclass\s+(?P<name>{ID})[^{{;]*\{{")


def _after_params(src: Source, open_paren: int) -> tuple[int, str]:
    """Past a parameter list and any return type: the offset and what comes (``{``/``=>``)."""
    i = src.close(open_paren)
    sk = src.skeleton
    while i < len(sk) and sk[i].isspace():
        i += 1
    if i < len(sk) and sk[i] == ":":  # a TypeScript return type
        depth = 0
        while i < len(sk):
            ch = sk[i]
            if ch in "(<[":
                depth += 1
            elif ch in ")>]":
                depth -= 1
            elif depth <= 0 and (ch == "{" or sk.startswith("=>", i) or ch == ";"):
                break
            i += 1
    if sk.startswith("=>", i):
        return i, "=>"
    return i, sk[i] if i < len(sk) else ""


def _body(src: Source, i: int, kind: str) -> tuple[int, int] | None:
    sk = src.skeleton
    if kind == "{":
        return i, src.close(i)
    if kind != "=>":
        return None
    j = i + 2
    while j < len(sk) and sk[j].isspace():
        j += 1
    if j < len(sk) and sk[j] == "{":
        return j, src.close(j)
    return j, src.statement_end(j)


def _functions(facts: FileFacts) -> None:
    src = facts.src
    for m in _CLASS.finditer(src.skeleton):
        brace = m.end() - 1
        facts.classes[m.group("name")] = (brace, src.close(brace))
    seen: set[int] = set()

    def add(name: str, decl: int, open_paren: int, *, need_arrow: bool, method: bool) -> None:
        if name in KEYWORDS or decl in seen:
            return
        i, kind = _after_params(src, open_paren)
        if need_arrow and kind != "=>":
            return
        if method and kind != "{":
            return
        body = _body(src, i, kind)
        if body is None:
            return
        seen.add(decl)
        cls = _class_of(facts, decl)
        qual = f"{cls}.{name}" if cls else name
        fid = f"{src.path}#{qual}"
        if any(f.id == fid for f in facts.functions):
            fid = f"{fid}@{src.line(decl)}"
        params = (open_paren + 1, src.close(open_paren) - 1)
        facts.functions.append(Function(fid, name, cls, src.path, src.at(decl), decl, params, body))

    sk = src.skeleton
    for m in _FUNC.finditer(sk):
        add(m.group("name"), m.start("name"), m.end() - 1, need_arrow=False, method=False)
    for m in _ARROW.finditer(sk):
        add(m.group("name"), m.start("name"), m.end() - 1, need_arrow=True, method=False)
    for m in _ARROW1.finditer(sk):
        decl = m.start("name")
        arrow = sk.index("=>", m.start())
        body = _body(src, arrow, "=>")
        if body and decl not in seen:
            seen.add(decl)
            name = m.group("name")
            cls = _class_of(facts, decl)
            fid = f"{src.path}#{cls + '.' if cls else ''}{name}"
            span = (sk.index("=", decl) + 1, arrow)
            facts.functions.append(
                Function(fid, name, cls, src.path, src.at(decl), decl, span, body)
            )
    for m in _PROP_FN.finditer(sk):
        add(m.group("name"), m.start("name"), m.end() - 1, need_arrow=True, method=False)
    for m in _METHOD.finditer(sk):
        add(m.group("name"), m.start("name"), m.end() - 1, need_arrow=False, method=True)
    facts.functions.sort(key=lambda f: f.decl)


def _class_of(facts: FileFacts, offset: int) -> str | None:
    best: tuple[int, str] | None = None
    for name, (a, b) in facts.classes.items():
        if a < offset < b and (best is None or a > best[0]):
            best = (a, name)
    if best is None:
        return None
    # only a member of the class itself, not a function nested in one of its methods
    return best[1] if facts.depth[offset] == facts.depth[best[0]] + 1 else None


def owner(facts: FileFacts, offset: int) -> str | None:
    """The innermost named function whose body holds ``offset``."""
    best: Function | None = None
    for f in facts.functions:
        if f.body[0] <= offset < f.body[1] and (best is None or f.body[0] >= best.body[0]):
            best = f
    return best.id if best else None


_REQUIRE = re.compile(rf"\b(?:const|let|var)\s+(?P<name>{ID})\s*=\s*require\s*\(\s*{LIT}\s*\)")
_REQUIRE_D = re.compile(
    rf"\b(?:const|let|var)\s*\{{(?P<names>[^}}]*)\}}\s*=\s*require\s*\(\s*{LIT}"
)
_IMPORT = re.compile(
    rf"\bimport\s+(?:type\s+)?(?P<default>{ID})?\s*,?\s*(?:\*\s*as\s+(?P<star>{ID}))?\s*"
    rf"(?:\{{(?P<names>[^}}]*)\}})?\s*from\s*{LIT}"
)


def _imports(facts: FileFacts) -> None:
    src = facts.src
    for m in _REQUIRE.finditer(src.skeleton):
        lit = _lit(src, m)
        if lit:
            facts.imports[m.group("name")] = (lit.value, "default")
    for m in _REQUIRE_D.finditer(src.skeleton):
        lit = _lit(src, m)
        if lit:
            for part in m.group("names").split(","):
                bits = [b.strip() for b in part.split(":")]
                if bits[0]:
                    facts.imports[bits[-1]] = (lit.value, bits[0])
    for m in _IMPORT.finditer(src.skeleton):
        lit = _lit(src, m)
        if not lit:
            continue
        if m.group("default"):
            facts.imports[m.group("default")] = (lit.value, "default")
        if m.group("star"):
            facts.imports[m.group("star")] = (lit.value, "*")
        for part in (m.group("names") or "").split(","):
            bits = part.replace("type ", "").split(" as ")
            if bits[0].strip():
                facts.imports[bits[-1].strip()] = (lit.value, bits[0].strip())


def resolve_module(spec: str, importer: str, known: set[str]) -> str | None:
    """The app file a relative import names, or None for a package or a file not found."""
    if not spec.startswith("."):
        return None
    base = PurePosixPath(importer).parent / spec
    parts: list[str] = []
    for part in base.parts:
        if part == "..":
            if parts:
                parts.pop()
        elif part != ".":
            parts.append(part)
    stem = "/".join(parts)
    for candidate in (
        stem,
        *(stem + e for e in EXTENSIONS),
        *(f"{stem}/index{e}" for e in EXTENSIONS),
    ):
        if candidate in known:
            return candidate
    return None


_ENTITY = re.compile(r"@Entity\s*\(")
_DEFINE = re.compile(rf"\b(?:const|let|var)\s+(?P<name>{ID})\s*=\s*[\w$.]+\.define\s*\(")
_NEW_QUEUE = re.compile(
    rf"(?:\b(?:const|let|var)\s+(?P<name>{ID})|this\.(?P<prop>{ID}))\s*=\s*new\s+Queue\s*\("
)
_KNEX_MAKE = re.compile(
    rf"(?:\b(?:const|let|var)\s+(?P<name>{ID})\s*=|module\.exports\s*=|export\s+default)\s*"
    r"(?:require\s*\(\s*['\"]knex['\"]\s*\)|knex|Knex)\s*\("
)
_EXPORT = re.compile(rf"(?:module\.exports\s*=|export\s+default)\s*(?P<name>{ID})\s*;?\s*$", re.M)


def first_pass(facts: FileFacts, shared: Shared) -> None:
    """Functions, imports, and the names that other files will use."""
    src = facts.src
    _functions(facts)
    _imports(facts)
    for m in _EXPORT.finditer(src.skeleton):
        facts.exported = m.group("name")
    for m in _ENTITY.finditer(src.skeleton):
        args = _args(src, m.end() - 1)
        table: str | None = None
        if args:
            lit = _arg_literal(src, args[0])
            if lit is None:
                named = re.search(rf"\bname\s*:\s*{LIT}", src.skeleton[args[0][0] : args[0][1]])
                if named:
                    found = src.literal_at(args[0][0] + named.start("q"))
                    table = found.value if found else None
            else:
                table = lit.value
        cls = _CLASS.search(src.skeleton, m.end())
        if cls:
            shared.entities[cls.group("name")] = table
    for m in _DEFINE.finditer(src.skeleton):
        args = _args(src, m.end() - 1)
        lit = _arg_literal(src, args[0]) if args else None
        rest = src.skeleton[args[0][1] : args[-1][1]] if args else ""
        named = re.search(rf"\btableName\s*:\s*{LIT}", rest)
        if named and args:
            found = src.literal_at(args[0][1] + named.start("q"))
            if found:
                lit = found
        if lit and not lit.computed:
            shared.models[m.group("name")] = lit.value
    for m in _NEW_QUEUE.finditer(src.skeleton):
        args = _args(src, m.end() - 1)
        lit = _arg_literal(src, args[0]) if args else None
        if lit and not lit.computed:
            shared.queues[m.group("name") or m.group("prop")] = lit.value
        else:
            _unresolved(
                facts,
                m.start(),
                "queue",
                "queue name is computed",
                _text(src, args[0]) if args else "",
            )
    for m in _KNEX_MAKE.finditer(src.code):  # the code view: 'knex' is a string
        if m.group("name"):
            facts.knex_vars.add(m.group("name"))
            if facts.exported == m.group("name"):
                shared.knex_files.add(src.path)
        else:
            shared.knex_files.add(src.path)
    prefix = re.search(rf"\.setGlobalPrefix\s*\(\s*{LIT}", src.skeleton)
    if prefix:
        lit = _lit(src, prefix)
        if lit:
            shared.global_prefix = lit.value


# --------------------------------------------------------------------------- pass 2


_PROP_TYPE = re.compile(
    rf"(?:(?:private|public|protected|readonly)\s+)+(?:readonly\s+)?(?P<prop>{ID})\s*:\s*(?P<type>{ID})"
)
_INJECT_REPO = re.compile(
    rf"@InjectRepository\s*\(\s*(?P<entity>{ID})\s*\)\s*(?:(?:private|public|protected|readonly)\s+)*(?P<prop>{ID})"
)
_INJECT_QUEUE = re.compile(
    rf"@InjectQueue\s*\(\s*{LIT}\s*\)\s*(?:(?:private|public|protected|readonly)\s+)*(?P<prop>{ID})"
)
_GET_REPO = re.compile(
    rf"\b(?P<name>{ID})\s*=\s*(?:[\w$.]+\.)?getRepository\s*\(\s*(?P<entity>{ID})\s*\)"
)


def second_pass(facts: FileFacts, shared: Shared, known: set[str]) -> None:
    """Routes, calls' receivers, and every effect, with the first pass's names known."""
    src = facts.src
    sk = src.skeleton
    for m in _PROP_TYPE.finditer(sk):
        cls = _enclosing_class(facts, m.start())
        if cls:
            facts.prop_types[(cls, m.group("prop"))] = m.group("type")
    for local, (spec, name) in facts.imports.items():
        target = resolve_module(spec, src.path, known)
        if target in shared.knex_files and name in ("default", "*"):
            facts.knex_vars.add(local)
    for (_cls, prop), typ in facts.prop_types.items():
        if typ == "Knex":
            facts.knex_props.add(prop)
    _express(facts)
    _nest(facts, shared)
    _sql(facts)
    _knex(facts)
    _typeorm(facts, shared)
    _sequelize(facts, shared)
    _prisma(facts)
    _redis(facts)
    _bull(facts, shared)
    _http(facts)
    for effect in facts.effects:
        effect.owner = owner(facts, effect.offset)


def _enclosing_class(facts: FileFacts, offset: int) -> str | None:
    best: tuple[int, str] | None = None
    for name, (a, b) in facts.classes.items():
        if a < offset < b and (best is None or a > best[0]):
            best = (a, name)
    return best[1] if best else None


def _effect(
    facts: FileFacts, offset: int, kind: str, target: str, access: str, via: str, detail: str = ""
) -> None:
    src = facts.src
    facts.effects.append(
        Effect(kind, target, access, via, src.at(offset), src.path, offset, detail=detail)
    )


def _unresolved(facts: FileFacts, offset: int, kind: str, why: str, text: str) -> None:
    facts.unresolved.append(Unresolved(kind, facts.src.at(offset), why, text[:120], offset))


# --- Express


_ROUTER = re.compile(rf"\b(?:const|let|var)\s+(?P<name>{ID})\s*=\s*(?:express\s*\.\s*)?Router\s*\(")
_APP = re.compile(rf"\b(?:const|let|var)\s+(?P<name>{ID})\s*=\s*express\s*\(\s*\)")
_VERB = re.compile(rf"{NOT_AFTER}(?P<obj>{ID})\s*\.\s*(?P<verb>get|post|put|patch|delete)\s*\(")
_USE = re.compile(rf"{NOT_AFTER}(?P<obj>{ID})\s*\.\s*use\s*\(")


def _express(facts: FileFacts) -> None:
    src = facts.src
    sk = src.skeleton
    facts.routers |= {m.group("name") for m in _ROUTER.finditer(sk)}
    facts.apps |= {m.group("name") for m in _APP.finditer(sk)}
    holders = facts.routers | facts.apps
    for m in _VERB.finditer(sk):
        if m.group("obj") not in holders:
            continue
        args = _args(src, m.end() - 1)
        if len(args) < 2:
            continue
        lit = _arg_literal(src, args[0])
        if lit is None or lit.computed:
            _unresolved(facts, m.start(), "route", "route path is computed", _text(src, args[0]))
            continue
        handler = args[-1]
        facts.routes.append(
            RawRoute(
                "express",
                m.group("verb").upper(),
                lit.value,
                src.path,
                src.at(m.start()),
                m.start(),
                router=m.group("obj"),
                handler_ref=_handler_ref(facts, handler),
                middleware=tuple(_text(src, a) for a in args[1:-1]),
            )
        )
    for m in _USE.finditer(sk):
        if m.group("obj") not in holders:
            continue
        args = _args(src, m.end() - 1)
        if not args:
            continue
        lit = _arg_literal(src, args[0])
        if lit is not None and len(args) >= 2:
            prefix, child = lit.value, args[-1]
        elif lit is None and len(args) >= 2:
            _unresolved(facts, m.start(), "mount", "mount prefix is computed", _text(src, args[0]))
            prefix, child = "{?}", args[-1]
        else:
            prefix, child = "", args[0]
        text = _text(src, child)
        req = re.fullmatch(rf"require\s*\(\s*{LIT}\s*\)", sk[child[0] : child[1]].strip())
        if req:
            found = src.literal_at(sk.index("require", child[0]) + req.start("q"))
            text = f"require:{found.value}" if found else text
        facts.mounts.append(Mount(src.path, m.group("obj"), prefix, text, src.at(m.start())))


def _handler_ref(facts: FileFacts, span: tuple[int, int]) -> str:
    """``fn:<id>`` for an inline function, else the handler's name as written."""
    src = facts.src
    text = src.skeleton[span[0] : span[1]].strip()
    if re.match(rf"(?:async\s+)?(?:function\b|\(|{ID}\s*=>)", text):
        start = span[0] + (
            len(src.skeleton[span[0] : span[1]]) - len(src.skeleton[span[0] : span[1]].lstrip())
        )
        arrow = src.skeleton.find("=>", start, span[1])
        brace = src.skeleton.find("{", start, span[1])
        if arrow >= 0 and (brace < 0 or arrow < brace):
            body = _body(src, arrow, "=>")
        elif brace >= 0:
            body = (brace, src.close(brace))
        else:
            body = None
        if body is None:
            return _text(src, span)
        paren = src.skeleton.find("(", start, span[1])
        params = (
            (paren + 1, src.close(paren) - 1)
            if 0 <= paren < (arrow if arrow >= 0 else brace)
            else (start, start)
        )
        fid = f"{src.path}#handler@{src.line(start)}"
        facts.functions.append(
            Function(fid, "handler", None, src.path, src.at(start), start, params, body)
        )
        return f"fn:{fid}"
    return " ".join(src.code[span[0] : span[1]].split())


# --- Nest


_CONTROLLER = re.compile(r"@Controller\s*\(")
_NEST_VERB = re.compile(r"@(?P<verb>Get|Post|Put|Patch|Delete|All)\s*\(")


def _nest(facts: FileFacts, shared: Shared) -> None:
    src = facts.src
    sk = src.skeleton
    prefixes: dict[str, str] = {}
    for m in _CONTROLLER.finditer(sk):
        args = _args(src, m.end() - 1)
        prefix = ""
        if args:
            lit = _arg_literal(src, args[0])
            named = re.search(rf"\bpath\s*:\s*{LIT}", sk[args[0][0] : args[0][1]])
            if lit is not None and not lit.computed:
                prefix = lit.value
            elif named:
                found = src.literal_at(args[0][0] + named.start("q"))
                prefix = found.value if found else ""
            else:
                _unresolved(
                    facts, m.start(), "route", "controller path is computed", _text(src, args[0])
                )
                continue
        declared = _CLASS.search(sk, m.end())
        if declared:
            prefixes[declared.group("name")] = prefix
    for m in _NEST_VERB.finditer(sk):
        cls = _enclosing_class(facts, m.start())
        if cls is None or cls not in prefixes:
            continue
        args = _args(src, m.end() - 1)
        sub = ""
        if args:
            lit = _arg_literal(src, args[0])
            if lit is None or lit.computed:
                _unresolved(
                    facts, m.start(), "route", "route path is computed", _text(src, args[0])
                )
                continue
            sub = lit.value
        method = next((f for f in facts.functions if f.decl > m.end() and f.cls == cls), None)
        if method is None:
            continue
        path = join_path(shared.global_prefix, prefixes[cls], sub)
        verb = "ALL" if m.group("verb") == "All" else m.group("verb").upper()
        facts.routes.append(
            RawRoute(
                "nest",
                verb,
                path,
                src.path,
                src.at(m.start()),
                m.start(),
                prefix=prefixes[cls],
                handler=method.id,
            )
        )


def join_path(*parts: str) -> str:
    bits = [p.strip("/") for p in parts if p and p.strip("/")]
    return "/" + "/".join(bits)


# --- SQL in strings


_SQL_START = re.compile(r"^\s*(?:select|insert|update|delete|with|replace)\b", re.I)
_SQL_TABLE = re.compile(
    r"\b(?P<verb>delete\s+from|insert\s+into|into|update|from|join)\b(?P<rest>\s*)(?P<table>\S*)",
    re.I,
)
_SQL_NOT_TABLES = {"set", "select", "lateral", "only", "unnest", "(", ""}


def _sql_shaped(text: str) -> bool:
    if not _SQL_START.match(text):
        return False
    low = text.lower()
    verb = low.split()[0]
    need = {
        "select": " from",
        "insert": " into",
        "update": " set ",
        "delete": " from",
        "with": " as",
        "replace": " into",
    }[verb]
    return need in low or (verb == "select" and "from" in low)


def _masked(lit: Literal) -> str:
    """The literal's text, each ``${...}`` the same length in NULs, so offsets hold."""
    if not lit.computed:
        return lit.value
    out = list(lit.value)
    for m in re.finditer(r"\$\{", lit.value):
        depth = 0
        for k in range(m.start() + 1, len(out)):
            ch = lit.value[k]
            depth += (ch == "{") - (ch == "}")
            if depth == 0:
                out[m.start() : k + 1] = ["\0"] * (k + 1 - m.start())
                break
    return "".join(out)


def _sql(facts: FileFacts) -> None:
    src = facts.src
    for lit in src.literals.values():
        text = _masked(lit)
        if not _sql_shaped(text):
            continue
        for m in _SQL_TABLE.finditer(text):
            verb = " ".join(m.group("verb").lower().split())
            token = m.group("table").rstrip(",;)").strip('`"[]')
            offset = lit.start + 1 + (m.start("table") if lit.quote == "`" else 0)
            if "\0" in token or (not token and m.end() == len(text)):
                shown = lit.value[m.start("table") : m.end("table")] if lit.quote == "`" else ""
                _unresolved(
                    facts,
                    offset,
                    "table",
                    "table name is computed",
                    f"{m.group('verb')} {shown or '<concatenated>'}".strip(),
                )
                continue
            if token.lower() in _SQL_NOT_TABLES or token.startswith("("):
                continue
            access = "read" if verb in ("from", "join") else "write"
            _effect(facts, offset, "table", token, access, "sql", f"{verb.upper()} {token}")


# --- knex


_STATEMENT_WRITE = re.compile(
    r"\.\s*(insert|update|del|delete|truncate|increment|decrement|upsert|merge)\s*\("
)
_STATEMENT_READ = re.compile(
    r"\.\s*(select|first|pluck|where\w*|count|max|min|sum|avg|orderBy|limit|join)\s*\("
)
_CHAIN_TABLE = re.compile(rf"\.\s*(?:from|table|into)\s*\(\s*{LIT}?")


def _access(statement: str) -> str:
    if _STATEMENT_WRITE.search(statement):
        return "write"
    if _STATEMENT_READ.search(statement):
        return "read"
    return "unknown"


def _knex(facts: FileFacts) -> None:
    src = facts.src
    sk = src.skeleton
    names = facts.knex_vars
    props = facts.knex_props
    if not names and not props:
        return
    alts = [rf"{NOT_AFTER}(?P<var>{'|'.join(map(re.escape, sorted(names)))})\b"] if names else []
    if props:
        alts.append(rf"\bthis\.(?P<prop>{'|'.join(map(re.escape, sorted(props)))})\b")
    pattern = re.compile("|".join(alts))
    facts.effect_names |= names
    for m in pattern.finditer(sk):
        after = m.end()
        rest = sk[after : after + 2].lstrip()
        if not rest or rest[0] not in "(.":
            continue
        if sk[after:].lstrip().startswith((".raw", ".transaction", ".destroy", ".schema", ".fn")):
            continue
        end = src.statement_end(after)
        statement = sk[m.start() : end]
        access = _access(statement)
        table: Literal | None = None
        computed_text = ""
        if sk[after:].lstrip().startswith("("):
            paren = sk.index("(", after)
            args = _args(src, paren)
            if not args:
                continue
            table = _arg_literal(src, args[0])
            computed_text = _text(src, args[0])
        else:
            chained = _CHAIN_TABLE.search(statement)
            if chained is None:
                continue
            if chained.group("q"):
                table = src.literal_at(m.start() + chained.start("q"))
            computed_text = statement[chained.end() :].split(")")[0].strip()
        if table is None or table.computed:
            _unresolved(facts, m.start(), "table", "knex table name is computed", computed_text)
            continue
        _effect(facts, m.start(), "table", table.value, access, "knex")


# --- TypeORM


def _op_access(op: str) -> str:
    if op in WRITE_OPS:
        return "write"
    if op in READ_OPS:
        return "read"
    return "unknown"


def _typeorm(facts: FileFacts, shared: Shared) -> None:
    src = facts.src
    sk = src.skeleton
    repos: dict[tuple[str, str], str] = {}
    for m in _INJECT_REPO.finditer(sk):
        cls = _enclosing_class(facts, m.start())
        if cls:
            repos[(cls, m.group("prop"))] = m.group("entity")
            facts.effect_props.add((cls, m.group("prop")))
    local: dict[str, str] = {m.group("name"): m.group("entity") for m in _GET_REPO.finditer(sk)}
    facts.effect_names |= set(local)

    def use(offset: int, entity: str, op: str) -> None:
        if entity not in shared.entities:
            _unresolved(
                facts,
                offset,
                "table",
                f"repository of {entity}: no @Entity {entity} in this app",
                op,
            )
            return
        table = shared.entities[entity]
        if table is None:
            _unresolved(
                facts,
                offset,
                "table",
                f"@Entity() of {entity} names no table: it comes from the naming strategy",
                op,
            )
            return
        _effect(facts, offset, "table", table, _op_access(op), "typeorm", f"{entity}.{op}")

    for m in re.finditer(rf"\bthis\.(?P<prop>{ID})\.(?P<op>{ID})\s*\(", sk):
        cls = _enclosing_class(facts, m.start())
        entity = repos.get((cls or "", m.group("prop")))
        if entity:
            use(m.start(), entity, m.group("op"))
    for m in re.finditer(rf"{NOT_AFTER}(?P<var>{ID})\.(?P<op>{ID})\s*\(", sk):
        if m.group("var") in local:
            use(m.start(), local[m.group("var")], m.group("op"))


# --- Sequelize

_SEQ_OPS = (
    "findAll|findOne|findByPk|findAndCountAll|count|max|min|sum|create|bulkCreate|update|"
    "destroy|upsert|findOrCreate|increment|decrement|restore"
)


def _sequelize(facts: FileFacts, shared: Shared) -> None:
    src = facts.src
    visible = {
        local: shared.models[name if name not in ("default", "*") else local]
        for local, (_spec, name) in facts.imports.items()
        if (name if name not in ("default", "*") else local) in shared.models
    }
    for m in _DEFINE.finditer(src.skeleton):
        if m.group("name") in shared.models:
            visible[m.group("name")] = shared.models[m.group("name")]
    if not visible:
        return
    facts.effect_names |= set(visible)
    names = "|".join(map(re.escape, sorted(visible)))
    for m in re.finditer(rf"{NOT_AFTER}(?P<model>{names})\.(?P<op>{_SEQ_OPS})\s*\(", src.skeleton):
        _effect(
            facts,
            m.start(),
            "table",
            visible[m.group("model")],
            _op_access(m.group("op")),
            "sequelize",
            f"{m.group('model')}.{m.group('op')}",
        )


# --- Prisma

_PRISMA_OPS = (
    "findMany|findUnique|findUniqueOrThrow|findFirst|findFirstOrThrow|count|aggregate|groupBy|"
    "create|createMany|update|updateMany|upsert|delete|deleteMany"
)


def _prisma(facts: FileFacts) -> None:
    src = facts.src
    holders = {"prisma"}
    holders |= {
        p for (_c, p), t in facts.prop_types.items() if t in ("PrismaService", "PrismaClient")
    }
    holders |= {
        m.group("name")
        for m in re.finditer(rf"\b(?P<name>{ID})\s*=\s*new\s+PrismaClient\s*\(", src.skeleton)
    }
    names = "|".join(map(re.escape, sorted(holders)))
    facts.effect_names |= holders
    pattern = rf"(?<![\w$])(?:this\.)?(?:{names})\.(?P<model>{ID})\.(?P<op>{_PRISMA_OPS})\s*\("
    for m in re.finditer(pattern, src.skeleton):
        if src.skeleton[m.start() - 1 : m.start()] == ".":
            continue
        _effect(
            facts,
            m.start(),
            "table",
            m.group("model"),
            _op_access(m.group("op")),
            "prisma",
            f"{m.group('model')}.{m.group('op')}",
        )


# --- Redis


def _redis(facts: FileFacts) -> None:
    src = facts.src
    ops = "|".join(sorted(REDIS_PRODUCE | REDIS_CONSUME))
    for m in re.finditer(rf"\.\s*(?P<op>{ops})\s*\(", src.skeleton):
        args = _args(src, m.end() - 1)
        if not args:
            continue
        lit = _arg_literal(src, args[0])
        if lit is None or lit.computed:
            _unresolved(
                facts,
                m.start(),
                "queue",
                f"redis {m.group('op')} key is computed",
                _text(src, args[0]),
            )
            continue
        access = "produce" if m.group("op") in REDIS_PRODUCE else "consume"
        _effect(facts, m.start(), "queue", lit.value, access, "redis", m.group("op"))


# --- Bull / BullMQ


def _bull(facts: FileFacts, shared: Shared) -> None:
    src = facts.src
    sk = src.skeleton
    props: dict[tuple[str, str], str] = {}
    for m in _INJECT_QUEUE.finditer(sk):
        cls = _enclosing_class(facts, m.start())
        lit = _lit(src, m)
        if cls and lit:
            props[(cls, m.group("prop"))] = lit.value
            facts.effect_props.add((cls, m.group("prop")))
    for m in _NEW_QUEUE.finditer(sk):
        if m.group("prop"):
            cls = _enclosing_class(facts, m.start())
            if cls and m.group("prop") in shared.queues:
                props[(cls, m.group("prop"))] = shared.queues[m.group("prop")]
                facts.effect_props.add((cls, m.group("prop")))
    visible = {
        local: shared.queues[name if name not in ("default", "*") else local]
        for local, (_spec, name) in facts.imports.items()
        if (name if name not in ("default", "*") else local) in shared.queues
    }
    for m in _NEW_QUEUE.finditer(sk):
        if m.group("name") and m.group("name") in shared.queues:
            visible[m.group("name")] = shared.queues[m.group("name")]
    facts.effect_names |= set(visible)
    for m in re.finditer(
        rf"(?:{NOT_AFTER}(?P<var>{ID})|\bthis\.(?P<prop>{ID}))\.(?P<op>add|addBulk|process)\s*\(",
        sk,
    ):
        if m.group("var"):
            queue = visible.get(m.group("var"))
        else:
            queue = props.get((_enclosing_class(facts, m.start()) or "", m.group("prop")))
        if queue:
            access = "consume" if m.group("op") == "process" else "produce"
            _effect(facts, m.start(), "queue", queue, access, "bull", m.group("op"))
    for pattern, via in (
        (r"\bnew\s+Worker\s*\(", "bull-worker"),
        (r"@Processor\s*\(", "bull-processor"),
    ):
        for m in re.finditer(pattern, sk):
            args = _args(src, m.end() - 1)
            lit = _arg_literal(src, args[0]) if args else None
            if lit is None or lit.computed:
                _unresolved(
                    facts,
                    m.start(),
                    "queue",
                    "worker queue name is computed",
                    _text(src, args[0]) if args else "",
                )
                continue
            _effect(facts, m.start(), "queue", lit.value, "consume", via)


# --- outbound HTTP

_URL = re.compile(r"^(?:https?:)?//(?P<host>[^/{}?#]+)(?P<path>.*)$")


def _http(facts: FileFacts) -> None:
    src = facts.src
    sk = src.skeleton
    verbs = "get|post|put|patch|delete|head|options|request"
    bases: dict[str, Literal | str] = {}
    for m in re.finditer(rf"\b(?P<name>{ID})\s*=\s*axios\.create\s*\(", sk):
        args = _args(src, m.end() - 1)
        found = _keyed(src, args[0], "baseURL") if args else None
        bases[m.group("name")] = found if found else "{?}"
    http_props = {p for (_c, p), t in facts.prop_types.items() if t == "HttpService"}
    facts.effect_names |= set(bases) | {"axios", "fetch", "got"}
    calls: list[tuple[re.Match[str], str, str]] = []
    for m in re.finditer(rf"{NOT_AFTER}axios\s*\.\s*(?P<verb>{verbs})\s*\(", sk):
        calls.append((m, m.group("verb"), "axios"))
    for m in re.finditer(rf"{NOT_AFTER}axios\s*\(", sk):
        calls.append((m, "", "axios"))
    for m in re.finditer(rf"{NOT_AFTER}fetch\s*\(", sk):
        calls.append((m, "", "fetch"))
    for m in re.finditer(
        rf"{NOT_AFTER}got\s*(?:\.\s*(?P<verb>get|post|put|patch|delete))?\s*\(", sk
    ):
        calls.append((m, m.group("verb") or "", "got"))
    if http_props:
        names = "|".join(map(re.escape, sorted(http_props)))
        for m in re.finditer(rf"\bthis\.(?:{names})\.(?:axiosRef\.)?(?P<verb>{verbs})\s*\(", sk):
            calls.append((m, m.group("verb"), "http-service"))
    if bases:
        names = "|".join(map(re.escape, sorted(bases)))
        for m in re.finditer(rf"{NOT_AFTER}(?P<inst>{names})\s*\.\s*(?P<verb>{verbs})\s*\(", sk):
            calls.append((m, m.group("verb"), f"axios:{m.group('inst')}"))
    for m, verb, via in calls:
        args = _args(src, m.end() - 1)
        if not args:
            continue
        url = _arg_literal(src, args[0])
        config = args[1] if len(args) > 1 else None
        if url is None and sk[args[0][0] : args[0][1]].strip().startswith("{"):
            config = args[0]  # axios({ url, method })
            url = _keyed(src, config, "url")
        if not verb:
            given = _keyed(src, config, "method") if config else None
            verb = given.value if given else ("get" if via in ("fetch", "got") else "")
        method = verb.upper() if verb and verb != "request" else "?"
        base = bases.get(via.split(":", 1)[1]) if via.startswith("axios:") else None
        _http_target(facts, m.start(), url, _text(src, args[0]), method, via.split(":")[0], base)


def _keyed(src: Source, span: tuple[int, int], key: str) -> Literal | None:
    """The literal given to ``key:`` inside an object argument, if it is one."""
    found = re.search(rf"\b{key}\s*:\s*{LIT}", src.skeleton[span[0] : span[1]])
    return src.literal_at(span[0] + found.start("q")) if found else None


def _http_target(
    facts: FileFacts,
    offset: int,
    url: Literal | None,
    written: str,
    method: str,
    via: str,
    base: Literal | str | None,
) -> None:
    if url is None:
        _unresolved(facts, offset, "http", "URL is computed", written)
        return
    text, exprs = template_text(url.value) if url.quote == "`" else (url.value, [])
    if base is not None:
        prefix = (
            base
            if isinstance(base, str)
            else (template_text(base.value)[0] if base.quote == "`" else base.value)
        )
        if not _URL.match(text):
            text = prefix.rstrip("/") + "/" + text.lstrip("/")
    found = _URL.match(text)
    if found:
        host, path = found.group("host"), found.group("path") or "/"
        _effect(facts, offset, "http", host, method, via, path)
        return
    if text.startswith("{") or "{?}" in text:
        _unresolved(
            facts,
            offset,
            "http",
            "host is computed; the path is kept",
            text if not exprs else f"{text} (from {', '.join(exprs)})",
        )
        _effect(
            facts,
            offset,
            "http",
            text.split("/", 1)[0],
            method,
            via,
            "/" + text.split("/", 1)[1] if "/" in text else "",
        )
        return
    _effect(facts, offset, "http", "(this origin)", method, via, text)


# --------------------------------------------------------------------------- calls


_THIS_PROP = re.compile(rf"\bthis\.(?P<prop>{ID})\.(?P<name>{ID})\s*\(")
_THIS = re.compile(rf"\bthis\.(?P<name>{ID})\s*\(")
_MEMBER = re.compile(rf"{NOT_AFTER}(?P<obj>{ID})\.(?P<name>{ID})\s*\(")
_BARE = re.compile(rf"{NOT_AFTER}(?P<name>{ID})\s*\(")


def calls_in(facts: FileFacts, fn: Function) -> list[Call]:
    """The calls a function's body makes, in source order, its own declarations left out."""
    src = facts.src
    a, b = fn.body
    body = src.skeleton[a:b]
    decls = {f.decl for f in facts.functions}
    out: list[Call] = []
    taken: set[int] = set()
    for m in _THIS_PROP.finditer(body):
        out.append(
            Call("prop", (m.group("prop"), m.group("name")), src.at(a + m.start()), a + m.start())
        )
        taken |= {a + m.start(), a + m.start("name")}
    for m in _THIS.finditer(body):
        if a + m.start() not in taken:
            out.append(Call("this", (m.group("name"),), src.at(a + m.start()), a + m.start()))
            taken.add(a + m.start("name"))
    for m in _MEMBER.finditer(body):
        if m.group("obj") in ("this", "super") or a + m.start() in taken:
            continue
        out.append(
            Call("member", (m.group("obj"), m.group("name")), src.at(a + m.start()), a + m.start())
        )
        taken.add(a + m.start("name"))
    for m in _BARE.finditer(body):
        start = a + m.start()
        if start in taken or start in decls or m.group("name") in KEYWORDS:
            continue
        before = src.skeleton[max(0, start - 12) : start]
        if re.search(r"(?:\bnew|\bfunction|@)\s*$", before):
            continue
        out.append(Call("bare", (m.group("name"),), src.at(start), start))
    out.sort(key=lambda c: c.offset)
    return out
