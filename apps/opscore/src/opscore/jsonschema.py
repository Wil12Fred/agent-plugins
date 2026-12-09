"""JSON Schema draft-07: checking a schema, validating an answer, reading a partial one.

Written here rather than taken as a dependency: a caller's schema checks a model's answer
(the model gateway's contract, and a channel that validates every answer it relays), which is
the keyword set below and nothing remote. What is
not implemented is refused by :func:`check` (``invalid_schema``) rather than ignored, so a
schema never validates more loosely than its author meant:

* ``$ref`` other than a local pointer (``#``, ``#/definitions/x``);
* ``format`` is accepted as an annotation and **not asserted** (draft-07 makes it optional);
* any keyword not listed in :data:`KEYWORDS`.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from typing import Any

ANNOTATIONS = frozenset(
    {
        "$schema",
        "$id",
        "$comment",
        "title",
        "description",
        "default",
        "examples",
        "readOnly",
        "writeOnly",
        "format",
        "contentMediaType",
        "contentEncoding",
    }
)
SCHEMA_ONE = frozenset(
    {
        "additionalProperties",
        "additionalItems",
        "not",
        "contains",
        "propertyNames",
        "if",
        "then",
        "else",
    }
)
SCHEMA_MAP = frozenset({"properties", "patternProperties", "definitions"})
SCHEMA_LIST = frozenset({"allOf", "anyOf", "oneOf"})
NUMBERS = frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"})
COUNTS = frozenset(
    {"minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties"}
)
OTHERS = frozenset(
    {"type", "enum", "const", "required", "pattern", "items", "uniqueItems", "dependencies", "$ref"}
)
KEYWORDS = ANNOTATIONS | SCHEMA_ONE | SCHEMA_MAP | SCHEMA_LIST | NUMBERS | COUNTS | OTHERS
TYPES = frozenset({"null", "boolean", "object", "array", "number", "string", "integer"})


# --- checking a schema -----------------------------------------------------------------
def check(schema: Any, *, object_root: bool = True) -> list[str]:
    """What makes ``schema`` unusable here, as ``path: problem`` lines; empty when usable."""
    problems: list[str] = []
    if not isinstance(schema, dict):
        return ["#: a schema must be an object"]
    if object_root and schema.get("type") != "object":
        problems.append('#: the answer is an object, so the root needs "type": "object"')
    _check(schema, "#", schema, problems)
    return problems


def _check(node: Any, where: str, root: Mapping[str, Any], out: list[str]) -> None:
    if isinstance(node, bool):
        return
    if not isinstance(node, dict):
        out.append(f"{where}: a schema must be an object or a boolean")
        return
    for key, value in node.items():
        at = f"{where}/{key}"
        if key not in KEYWORDS:
            out.append(f"{at}: unsupported keyword")
        elif key in SCHEMA_ONE:
            _check(value, at, root, out)
        elif key in SCHEMA_MAP:
            if not isinstance(value, dict):
                out.append(f"{at}: expected an object of schemas")
                continue
            for name, sub in value.items():
                if key == "patternProperties":
                    _check_pattern(name, f"{at}/{name}", out)
                _check(sub, f"{at}/{name}", root, out)
        elif key in SCHEMA_LIST:
            if not isinstance(value, list) or not value:
                out.append(f"{at}: expected a non-empty list of schemas")
                continue
            for index, sub in enumerate(value):
                _check(sub, f"{at}/{index}", root, out)
        elif key in NUMBERS:
            if not _is_number(value) or (key == "multipleOf" and value <= 0):
                out.append(f"{at}: expected a number" + (" above 0" if key == "multipleOf" else ""))
        elif key in COUNTS:
            if not (isinstance(value, int) and not isinstance(value, bool) and value >= 0):
                out.append(f"{at}: expected a whole number, 0 or more")
        elif key == "type":
            names = value if isinstance(value, list) else [value]
            if not names or any(n not in TYPES for n in names):
                out.append(f"{at}: expected one of {', '.join(sorted(TYPES))}")
        elif key == "enum":
            if not isinstance(value, list) or not value:
                out.append(f"{at}: expected a non-empty list")
        elif key == "required":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                out.append(f"{at}: expected a list of property names")
        elif key == "pattern":
            if not isinstance(value, str):
                out.append(f"{at}: expected a regular expression")
            else:
                _check_pattern(value, at, out)
        elif key == "items":
            if isinstance(value, list):
                for index, sub in enumerate(value):
                    _check(sub, f"{at}/{index}", root, out)
            else:
                _check(value, at, root, out)
        elif key == "uniqueItems":
            if not isinstance(value, bool):
                out.append(f"{at}: expected true or false")
        elif key == "dependencies":
            if not isinstance(value, dict):
                out.append(f"{at}: expected an object")
                continue
            for name, sub in value.items():
                if isinstance(sub, list):
                    if not all(isinstance(v, str) for v in sub):
                        out.append(f"{at}/{name}: expected property names")
                else:
                    _check(sub, f"{at}/{name}", root, out)
        elif key == "$ref":
            if not isinstance(value, str) or not value.startswith("#"):
                out.append(f"{at}: only a local reference (#...) is supported")
            elif _resolve(root, value) is _MISSING:
                out.append(f"{at}: {value} points at nothing")


def _check_pattern(pattern: str, at: str, out: list[str]) -> None:
    try:
        re.compile(pattern)
    except re.error as exc:
        out.append(f"{at}: not a usable regular expression ({exc})")


_MISSING = object()


def _resolve(root: Mapping[str, Any], ref: str) -> Any:
    node: Any = root
    for part in ref.removeprefix("#").split("/"):
        if not part:
            continue
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return _MISSING
    return node


# --- validating an answer --------------------------------------------------------------
def validate(instance: Any, schema: Any) -> list[str]:
    """Every way ``instance`` fails ``schema``, as ``path: problem`` lines. ``schema`` must
    have passed :func:`check`."""
    out: list[str] = []
    _validate(instance, schema, "$", schema, out, 0)
    return out


def _type_of(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "integer" if value.is_integer() else "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _matches_type(value: Any, name: str) -> bool:
    found = _type_of(value)
    return found == name or (name == "number" and found == "integer")


def _equal(one: Any, other: Any) -> bool:
    if isinstance(one, bool) or isinstance(other, bool):
        return type(one) is type(other) and one == other
    if isinstance(one, dict) and isinstance(other, dict):
        return one.keys() == other.keys() and all(_equal(one[k], other[k]) for k in one)
    if isinstance(one, list) and isinstance(other, list):
        return len(one) == len(other) and all(_equal(a, b) for a, b in zip(one, other, strict=True))
    return bool(one == other)


def _validate(
    value: Any, schema: Any, path: str, root: Mapping[str, Any], out: list[str], depth: int
) -> None:
    if depth > 64:
        out.append(f"{path}: the schema refers to itself too deeply")
        return
    if schema is True:
        return
    if schema is False:
        out.append(f"{path}: nothing is allowed here")
        return
    if "$ref" in schema:  # draft-07: $ref ignores its siblings
        _validate(value, _resolve(root, schema["$ref"]), path, root, out, depth + 1)
        return

    def sub(v: Any, s: Any, p: str) -> list[str]:
        found: list[str] = []
        _validate(v, s, p, root, found, depth + 1)
        return found

    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_matches_type(value, n) for n in names):
            out.append(f"{path}: expected {' or '.join(names)}, got {_type_of(value)}")
            return
    if "enum" in schema and not any(_equal(value, e) for e in schema["enum"]):
        out.append(f"{path}: must be one of {json.dumps(schema['enum'])}")
    if "const" in schema and not _equal(value, schema["const"]):
        out.append(f"{path}: must be {json.dumps(schema['const'])}")

    if _is_number(value):
        _numbers(value, schema, path, out)
    elif isinstance(value, str):
        length = len(value)
        if "minLength" in schema and length < schema["minLength"]:
            out.append(f"{path}: shorter than {schema['minLength']} characters")
        if "maxLength" in schema and length > schema["maxLength"]:
            out.append(f"{path}: longer than {schema['maxLength']} characters")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{path}: does not match {schema['pattern']}")
    elif isinstance(value, list):
        _array(value, schema, path, out, sub)
    elif isinstance(value, dict):
        _object(value, schema, path, out, sub)

    for one in schema.get("allOf", []):
        out.extend(sub(value, one, path))
    if "anyOf" in schema and not any(not sub(value, s, path) for s in schema["anyOf"]):
        out.append(f"{path}: matches none of anyOf")
    if "oneOf" in schema:
        passing = sum(1 for s in schema["oneOf"] if not sub(value, s, path))
        if passing != 1:
            out.append(f"{path}: matches {passing} of oneOf, expected exactly 1")
    if "not" in schema and not sub(value, schema["not"], path):
        out.append(f"{path}: must not match the schema under not")
    if "if" in schema:
        branch = "then" if not sub(value, schema["if"], path) else "else"
        if branch in schema:
            out.extend(sub(value, schema[branch], path))


def _numbers(value: float, schema: Mapping[str, Any], path: str, out: list[str]) -> None:
    if "minimum" in schema and value < schema["minimum"]:
        out.append(f"{path}: below the minimum {schema['minimum']}")
    if "maximum" in schema and value > schema["maximum"]:
        out.append(f"{path}: above the maximum {schema['maximum']}")
    if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
        out.append(f"{path}: must be above {schema['exclusiveMinimum']}")
    if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
        out.append(f"{path}: must be below {schema['exclusiveMaximum']}")
    if "multipleOf" in schema:
        quotient = value / schema["multipleOf"]
        if not math.isclose(quotient, round(quotient), rel_tol=0, abs_tol=1e-9):
            out.append(f"{path}: not a multiple of {schema['multipleOf']}")


def _array(
    value: list[Any], schema: Mapping[str, Any], path: str, out: list[str], sub: Any
) -> None:
    if "minItems" in schema and len(value) < schema["minItems"]:
        out.append(f"{path}: fewer than {schema['minItems']} items")
    if "maxItems" in schema and len(value) > schema["maxItems"]:
        out.append(f"{path}: more than {schema['maxItems']} items")
    if schema.get("uniqueItems"):
        for i, item in enumerate(value):
            if any(_equal(item, other) for other in value[:i]):
                out.append(f"{path}[{i}]: repeats an earlier item")
    items = schema.get("items")
    if isinstance(items, list):
        for i, item in enumerate(value):
            if i < len(items):
                out.extend(sub(item, items[i], f"{path}[{i}]"))
            elif "additionalItems" in schema:
                out.extend(sub(item, schema["additionalItems"], f"{path}[{i}]"))
    elif items is not None:
        for i, item in enumerate(value):
            out.extend(sub(item, items, f"{path}[{i}]"))
    if "contains" in schema and not any(not sub(i, schema["contains"], path) for i in value):
        out.append(f"{path}: no item matches contains")


def _object(
    value: dict[str, Any], schema: Mapping[str, Any], path: str, out: list[str], sub: Any
) -> None:
    for name in schema.get("required", []):
        if name not in value:
            out.append(f"{path}.{name}: required")
    if "minProperties" in schema and len(value) < schema["minProperties"]:
        out.append(f"{path}: fewer than {schema['minProperties']} properties")
    if "maxProperties" in schema and len(value) > schema["maxProperties"]:
        out.append(f"{path}: more than {schema['maxProperties']} properties")
    properties = schema.get("properties", {})
    patterns = schema.get("patternProperties", {})
    for name, item in value.items():
        at = f"{path}.{name}"
        matched = False
        if name in properties:
            matched = True
            out.extend(sub(item, properties[name], at))
        for pattern, pattern_schema in patterns.items():
            if re.search(pattern, name):
                matched = True
                out.extend(sub(item, pattern_schema, at))
        if not matched and "additionalProperties" in schema:
            extra = schema["additionalProperties"]
            if extra is False:
                out.append(f"{at}: not an allowed property")
            else:
                out.extend(sub(item, extra, at))
        if "propertyNames" in schema and sub(name, schema["propertyNames"], at):
            out.append(f"{at}: the property name is not allowed")
    for name, dependency in schema.get("dependencies", {}).items():
        if name not in value:
            continue
        if isinstance(dependency, list):
            for needed in dependency:
                if needed not in value:
                    out.append(f"{path}.{needed}: required when {name} is present")
        else:
            out.extend(sub(value, dependency, path))


# --- reading an answer -----------------------------------------------------------------
_FENCE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n(.*)\n```\s*$", re.DOTALL)


def parse_answer(text: str) -> tuple[Any, str]:
    """The JSON value in a model's answer, and ``""``; or ``None`` and why it is not one.

    A fenced block (```json ... ```) is unwrapped: some models fence even when told not to,
    and the fence is not part of the answer.
    """
    stripped = text.strip()
    fenced = _FENCE.match(stripped)
    if fenced:
        stripped = fenced.group(1).strip()
    try:
        return json.loads(stripped), ""
    except json.JSONDecodeError as exc:
        return None, f"the answer is not JSON ({exc.msg} at character {exc.pos})"


def partial(text: str) -> Any:
    """Best effort: the object a JSON prefix is heading for, or ``None``.

    Closes an open string, drops a dangling key, comma or half-written literal, and closes
    every open bracket. A value it cannot finish yet is left out rather than guessed.
    """
    stripped = text.strip()
    fenced = stripped.startswith("```")
    if fenced:
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
    start = stripped.find("{")
    if start < 0:
        return None
    body = stripped[start:]
    for cut in range(len(body), max(len(body) - 64, 0), -1):
        candidate = _closed(body[:cut])
        if candidate is None:
            continue
        try:
            found = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        return found if isinstance(found, dict) else None
    return None


def _closed(prefix: str) -> str | None:
    stack: list[str] = []
    in_string = escaped = False
    for char in prefix:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]":
            if not stack:
                return None
            stack.pop()
    text = prefix
    if in_string:
        if escaped:
            text = text[:-1]
        text += '"'
    text = text.rstrip()
    if text.endswith(","):
        text = text[:-1]
    # A key with no value yet fails to parse; the caller trims further back.
    return text + "".join(reversed(stack))
