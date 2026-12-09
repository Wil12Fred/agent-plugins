"""The messages format <-> the Responses API, both ways, streaming and not.

Ported to Python from the MIT-licensed translator named in this package's ``NOTICE``, read at
source level on 2026-12-08 and never run; its test cases are carried as fixtures under
``tests/fixtures``. Licence and copyright: ``NOTICE``.

Left out on purpose, because they belong to a subscription client the spec puts out of scope:
client ids, originators, pinned user agents, assistant "phases" and the commentary relay built
on them, and the store/include defaults of that client. Also left out, as known losses rather
than translated: server tools (web search), signed thinking blocks replayed across turns,
deferred tool loading, prompt caching. Every one of those is *listed* in
:attr:`Translated.dropped` when a request carries it, never removed silently.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from model_gateway.ports import SseEvent, Translated

NAME_LIMIT = 64
"""The Responses API's limit on a function name and on a call id."""
REMINDER_START = "<system-reminder>"
REMINDER_END = "</system-reminder>"
SUMMARY_SEPARATOR = "\n\n"
HANDLED = frozenset(
    {
        "model",
        "messages",
        "system",
        "max_tokens",
        "max_output_tokens",
        "stream",
        "tools",
        "tool_choice",
        "thinking",
        "output_config",
        "temperature",
        "top_p",
        "service_tier",
        "speed",
    }
)
"""Top-level fields the translation carries. Any other is listed as dropped."""
_SERVER_TOOL = re.compile(r"^web_search_\d+$")
_BILLING = re.compile(r"^x-[a-z0-9-]*billing-header:", re.IGNORECASE)
_GATEWAY_TOOL = re.compile(r"^(?:mcp_)?([a-z][a-z0-9-]*?)-[0-9a-f]{6,}(?:-[0-9a-f]+)*_(.+)$")
_ID_SANITIZER = re.compile(r"[^a-zA-Z0-9_-]")
SCHEMA_MAPS = (
    "properties",
    "$defs",
    "definitions",
    "patternProperties",
    "dependentSchemas",
    "dependencies",
)
SCHEMA_VALUES = (
    "items",
    "prefixItems",
    "contains",
    "additionalProperties",
    "propertyNames",
    "unevaluatedProperties",
    "unevaluatedItems",
    "additionalItems",
    "contentSchema",
    "anyOf",
    "oneOf",
    "allOf",
    "not",
    "if",
    "then",
    "else",
)
BUDGET_LEVELS = (
    (0, "none"),
    (512, "minimal"),
    (1024, "low"),
    (8192, "medium"),
    (24576, "high"),
    (32768, "xhigh"),
)


# --- names and ids -----------------------------------------------------------------------
def shorten_id(ident: str) -> str:
    """A call id within the limit: a stable prefix and a hash of the whole."""
    if len(ident) <= NAME_LIMIT:
        return ident
    suffix = "_" + hashlib.sha256(ident.encode()).hexdigest()[:16]
    return ident[: NAME_LIMIT - len(suffix)] + suffix


def shorten_name(name: str) -> str:
    """One tool name within the limit; an MCP name keeps its server and tool readable."""
    if len(name) <= NAME_LIMIT:
        return name
    if name.startswith("mcp__"):
        index = name.rfind("__")
        if index > 0:
            rest = name[index + 2 :]
            candidate = "mcp__" + rest
            if len(candidate) <= NAME_LIMIT:
                return candidate
            found = _GATEWAY_TOOL.match(rest)
            if found:
                readable = f"mcp__{found.group(1)}_{found.group(2)}"
                if len(readable) <= NAME_LIMIT:
                    return readable
            return candidate[:NAME_LIMIT]
    return name[:NAME_LIMIT]


def short_name_map(names: Iterable[str]) -> dict[str, str]:
    """Original -> short, unique among the given names (``_1``, ``_2`` on a collision)."""
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for name in names:
        if name in mapping:
            continue
        candidate = shorten_name(name)
        if candidate in used:
            base, number = candidate, 1
            while True:
                suffix = f"_{number}"
                trial = base[: max(NAME_LIMIT - len(suffix), 0)] + suffix
                if trial not in used:
                    candidate = trial
                    break
                number += 1
        used.add(candidate)
        mapping[name] = candidate
    return mapping


def tool_names(body: Mapping[str, Any]) -> dict[str, str]:
    tools = body.get("tools")
    if not isinstance(tools, list):
        return {}
    names = [t["name"] for t in tools if isinstance(t, dict) and isinstance(t.get("name"), str)]
    return short_name_map([n for n in names if n])


def sanitize_id(ident: str) -> str:
    return _ID_SANITIZER.sub("_", ident) or "toolu_unknown"


# --- schemas -----------------------------------------------------------------------------
def _unsupported_escape(pattern: str) -> bool:
    """``\\p{..}``, ``\\P{..}`` or ``\\0``: escapes the target's regex engine rejects."""
    index = 0
    while index < len(pattern):
        if pattern[index] != "\\":
            index += 1
            continue
        if index + 1 >= len(pattern):
            break
        following = pattern[index + 1]
        if following in "pP" and index + 2 < len(pattern) and pattern[index + 2] == "{":
            return True
        if following == "0":
            return True
        index += 2
    return False


def _strip_dialect(node: Any) -> None:
    if isinstance(node, list):
        for item in node:
            _strip_dialect(item)
        return
    if not isinstance(node, dict):
        return
    node.pop("$schema", None)
    node.pop("$id", None)
    if isinstance(node.get("pattern"), str) and _unsupported_escape(node["pattern"]):
        del node["pattern"]
    patterns = node.get("patternProperties")
    if isinstance(patterns, dict):
        for key in list(patterns):
            if _unsupported_escape(key):
                del patterns[key]
            else:
                _strip_dialect(patterns[key])
    for key in SCHEMA_MAPS:
        if key != "patternProperties" and isinstance(node.get(key), dict):
            for sub in node[key].values():
                _strip_dialect(sub)
    for key in SCHEMA_VALUES:
        if isinstance(node.get(key), dict | list):
            _strip_dialect(node[key])


def normalize_parameters(raw: Any) -> dict[str, Any]:
    """A tool's input schema as the target accepts it: an object schema, no dialect keys."""
    if not isinstance(raw, dict):
        return {"type": "object", "properties": {}}
    root: dict[str, Any] = json.loads(json.dumps(raw))
    _strip_dialect(root)
    kind = root.get("type")
    is_object = False
    if kind in (None, ""):
        root["type"] = "object"
        is_object = True
    elif kind == "object" or (isinstance(kind, list) and "object" in kind):
        is_object = True
    if is_object and root.get("properties") is None:
        root["properties"] = {}
    return root


def misses_required(schema: Any) -> bool:
    """Whether some object in ``schema`` declares a property it does not require. Strict mode
    on the target requires every declared property."""
    if isinstance(schema, list):
        return any(misses_required(s) for s in schema)
    if not isinstance(schema, dict):
        return False
    properties = schema.get("properties")
    if isinstance(properties, dict):
        required = schema.get("required")
        if not isinstance(required, list):
            if properties:
                return True
        elif any(name not in required for name in properties):
            return True
    for key in SCHEMA_MAPS:
        if isinstance(schema.get(key), dict) and any(
            misses_required(s) for s in schema[key].values()
        ):
            return True
    return any(key in schema and misses_required(schema[key]) for key in SCHEMA_VALUES)


def strict_compatible(schema: Any) -> bool:
    """Every object closed (``additionalProperties: false``) and every property required."""
    if misses_required(schema):
        return False

    def closed(node: Any) -> bool:
        if isinstance(node, list):
            return all(closed(n) for n in node)
        if not isinstance(node, dict):
            return True
        kind = node.get("type")
        if (kind == "object" or (isinstance(kind, list) and "object" in kind)) and node.get(
            "additionalProperties"
        ) is not False:
            return False
        for key in SCHEMA_MAPS:
            if isinstance(node.get(key), dict) and not all(closed(s) for s in node[key].values()):
                return False
        return all(closed(node[key]) for key in SCHEMA_VALUES if key in node)

    return closed(schema)


# --- content parts -----------------------------------------------------------------------
def image_part(source: Any) -> dict[str, Any] | None:
    if not isinstance(source, dict):
        return None
    data = source.get("data") or source.get("base64")
    if isinstance(data, str) and data:
        media = source.get("media_type") or source.get("mime_type") or "application/octet-stream"
        return {"type": "input_image", "image_url": f"data:{media};base64,{data}"}
    url = source.get("url")
    if source.get("type") == "url" and isinstance(url, str) and _http(url):
        return {"type": "input_image", "image_url": url.strip()}
    if source.get("type") == "file" and source.get("file_id"):
        return {"type": "input_image", "file_id": source["file_id"]}
    return None


def _http(url: str) -> bool:
    lowered = url.strip().lower()
    return lowered.startswith(("http://", "https://"))


def _document_header(part: Mapping[str, Any]) -> str:
    title = str(part.get("title") or "").strip()
    context = str(part.get("context") or "").strip()
    lines = ([f"Document: {title}"] if title else []) + ([f"Context: {context}"] if context else [])
    return "\n".join(lines)


def document_text(part: Mapping[str, Any]) -> str | None:
    source = part.get("source")
    if not isinstance(source, dict) or source.get("type") != "text":
        return None
    data = source.get("data")
    if not isinstance(data, str) or not data.strip():
        return None
    header = _document_header(part)
    return f"{header}\n{data}" if header else data


def document_content(part: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """A ``content`` document's text and images, its header first; ``None`` when not one."""
    source = part.get("source")
    if not isinstance(source, dict) or source.get("type") != "content":
        return None
    content = source.get("content")
    found: list[dict[str, Any]] = []
    items = [content] if isinstance(content, str) else content if isinstance(content, list) else []
    for item in items:
        if isinstance(item, str) and item.strip():
            found.append(text_part(item))
        elif isinstance(item, dict) and item.get("type") == "text" and str(item.get("text", "")):
            found.append(text_part(str(item["text"])))
        elif isinstance(item, dict) and item.get("type") == "image":
            image = image_part(item.get("source"))
            if image is not None:
                found.append(image)
    header = _document_header(part)
    if found and header:
        found.insert(0, text_part(header))
    return found or None


def document_file(part: Mapping[str, Any]) -> dict[str, Any] | None:
    source = part.get("source")
    if not isinstance(source, dict):
        return None
    filename = str(part.get("filename") or part.get("title") or "").strip()
    if source.get("type") == "base64":
        media = str(source.get("media_type") or "").strip()
        data = source.get("data") or source.get("base64")
        if media.lower() != "application/pdf" or not data:
            return None
        return {
            "type": "input_file",
            "file_data": f"data:{media};base64,{data}",
            "filename": filename or "document.pdf",
        }
    if source.get("type") == "url":
        url = str(source.get("url") or "").strip()
        if not _http(url):
            return None
        found: dict[str, Any] = {"type": "input_file", "file_url": url}
        if filename:
            found["filename"] = filename
        return found
    return None


def text_part(text: str, kind: str = "input_text") -> dict[str, Any]:
    return {"type": kind, "text": text}


def tool_result_document(part: Mapping[str, Any]) -> list[dict[str, Any]]:
    text = document_text(part)
    if text is not None:
        return [text_part(text)]
    expanded = document_content(part)
    if expanded:
        return expanded
    found = document_file(part)
    if found is not None:
        return [found]
    return [text_part("[Unsupported document content]")]


def _reminder(content: Any) -> str | None:
    parts: list[str] = []
    if isinstance(content, str):
        if content and not _BILLING.match(content.lstrip()):
            parts.append(content)
    elif isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = str(item.get("text") or "")
                if text and not _BILLING.match(text.lstrip()):
                    parts.append(text)
    text = "\n".join(parts)
    if not text.strip():
        return None
    return f"{REMINDER_START}\n{text}\n{REMINDER_END}"


def _sendable(items: list[dict[str, Any]]) -> bool:
    """Whether a turn still says something: a non-empty part or a tool output. Reminders the
    gateway added do not count."""
    for item in items:
        if item.get("type") == "function_call_output":
            return True
        for part in item.get("content") or []:
            text = part.get("text")
            if part.get("type") != "input_text" or (text and not text.startswith(REMINDER_START)):
                return True
    return False


def _align_results(content: list[Any], pending: list[str]) -> list[Any]:
    """Tool results in the order their calls were made, when they answer exactly those."""
    slots = [
        i for i, p in enumerate(content) if isinstance(p, dict) and p.get("type") == "tool_result"
    ]
    if len(slots) != len(pending):
        return content
    results = [content[i] for i in slots]
    ordered: list[Any] = []
    used = [False] * len(results)
    for ident in pending:
        match = next(
            (
                n
                for n, r in enumerate(results)
                if not used[n] and ident and r.get("tool_use_id") == ident
            ),
            -1,
        )
        if match < 0:
            return content
        used[match] = True
        ordered.append(results[match])
    aligned = list(content)
    for slot, result in zip(slots, ordered, strict=True):
        aligned[slot] = result
    return aligned


# --- the request -------------------------------------------------------------------------
@dataclass
class RequestState:
    """What the answer needs from the request: the short tool names to restore."""

    short_to_original: dict[str, str] = field(default_factory=dict)


def _effort_for_budget(budget: int) -> str | None:
    if budget < -1:
        return None
    if budget == -1:
        return "medium"
    for limit, level in BUDGET_LEVELS:
        if budget <= limit:
            return level
    return "xhigh"


def _cache_controls(node: Any) -> int:
    if isinstance(node, dict):
        return int("cache_control" in node) + sum(_cache_controls(v) for v in node.values())
    if isinstance(node, list):
        return sum(_cache_controls(v) for v in node)
    return 0


def convert_request(
    body: Mapping[str, Any], headers: Mapping[str, str], model: str
) -> tuple[dict[str, Any], list[str], RequestState]:
    """The Responses body for a messages body, what it could not carry, and the state."""
    dropped: list[str] = []
    out: dict[str, Any] = {"model": model, "instructions": "", "input": []}
    for name, value in headers.items():
        if name.lower().endswith("-beta") and value:
            dropped += [f"beta {v.strip()}" for v in value.split(",") if v.strip()]
    for key in sorted(set(body) - HANDLED):
        dropped.append(f"field {key}")
    caches = _cache_controls(body)
    if caches:
        dropped.append(f"cache_control x{caches}")

    names = tool_names(body)
    state = RequestState({short: original for original, short in names.items()})
    limit = body.get("max_tokens") if "max_tokens" in body else body.get("max_output_tokens")
    if isinstance(limit, int) and not isinstance(limit, bool):
        out["max_output_tokens"] = limit

    items: list[dict[str, Any]] = out["input"]
    system = body.get("system")
    system_parts = []
    for text in (
        [system]
        if isinstance(system, str)
        else [b.get("text") for b in system if isinstance(b, dict) and b.get("type") == "text"]
        if isinstance(system, list)
        else []
    ):
        if isinstance(text, str) and text and not _BILLING.match(text.lstrip()):
            system_parts.append(text_part(text))
    if system_parts:
        items.append({"type": "message", "role": "developer", "content": system_parts})

    pending_calls: list[str] = []
    pending_reminders: list[dict[str, Any]] = []
    thinking_dropped = 0
    for message in body.get("messages") or []:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = message.get("content")
        if role == "system":
            text = _reminder(content)
            if text is not None:
                reminder = {"type": "message", "role": "user", "content": [text_part(text)]}
                (pending_reminders if pending_calls else items).append(reminder)
            continue
        if role == "user" and pending_calls and isinstance(content, list):
            content = _align_results(content, pending_calls)
        pending_calls = []
        parts: list[dict[str, Any]] = []
        lost: list[str] = []
        before = len(items)
        text_kind = "output_text" if role == "assistant" else "input_text"

        def flush(role: Any = role, parts: list[dict[str, Any]] = parts) -> None:
            if parts:
                items.append({"type": "message", "role": role, "content": list(parts)})
                parts.clear()

        def release() -> None:
            if pending_reminders:
                items.extend(pending_reminders)
                pending_reminders.clear()

        if isinstance(content, str):
            parts.append(text_part(content, text_kind))
            flush()
            release()
            continue
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            kind = part.get("type")
            if kind == "text":
                release()
                parts.append(text_part(str(part.get("text") or ""), text_kind))
            elif kind in ("thinking", "redacted_thinking"):
                thinking_dropped += 1
            elif kind == "image":
                release()
                image = image_part(part.get("source"))
                if image is not None:
                    parts.append(image)
                else:
                    lost.append("image")
            elif kind in ("document", "container_upload"):
                release()
                if kind == "document":
                    text = document_text(part)
                    if text is not None:
                        parts.append(text_part(text, text_kind))
                        continue
                    expanded = document_content(part)
                    if expanded:
                        parts.extend(expanded)
                        continue
                found = document_file(part)
                if found is not None:
                    parts.append(found)
                else:
                    lost.append(str(kind))
            elif kind == "tool_use":
                flush()
                ident = str(part.get("id") or "")
                if ident:
                    pending_calls.append(ident)
                name = str(part.get("name") or "")
                arguments = part.get("input")
                items.append(
                    {
                        "type": "function_call",
                        "call_id": shorten_id(ident),
                        "name": names.get(name, shorten_name(name)),
                        "arguments": "{}"
                        if arguments is None
                        else json.dumps(arguments, ensure_ascii=False, separators=(",", ":")),
                    }
                )
            elif kind == "tool_result":
                flush()
                items.append(_tool_result(part))
            elif kind in ("server_tool_use", "web_search_tool_result"):
                dropped.append(f"server tool block {kind}")
            else:
                dropped.append(f"content {kind}")
        flush()
        release()
        dropped += [f"unsupported content part: {kind}" for kind in lost]
        sent = items[before:]
        if role == "user" and lost and not _sendable(sent):
            dropped.append(f"user turn left empty: unsupported content part: {lost[0]}")
    if pending_reminders:
        items.extend(pending_reminders)
    if thinking_dropped:
        dropped.append(f"thinking blocks from earlier turns x{thinking_dropped}")

    _tools(body, out, names, dropped)
    _reasoning(body, out)
    tier = body.get("service_tier")
    if isinstance(tier, str) and tier.strip().lower() in ("fast", "priority"):
        out["service_tier"] = "priority"
    if body.get("speed") == "fast":
        out["service_tier"] = "priority"
    out["stream"] = bool(body.get("stream"))
    for key in ("temperature", "top_p"):
        if key in body:
            out[key] = body[key]
    _text_format(body, out)
    return out, dropped, state


def _tool_result(part: Mapping[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = {
        "type": "function_call_output",
        "call_id": shorten_id(str(part.get("tool_use_id") or "")),
    }
    content = part.get("content")
    if isinstance(content, list):
        rich: list[dict[str, Any]] = []
        for piece in content:
            if not isinstance(piece, dict):
                continue
            kind = piece.get("type")
            if kind == "image":
                image = image_part(piece.get("source"))
                if image is not None:
                    rich.append(image)
            elif kind == "document":
                rich.extend(tool_result_document(piece))
            elif kind == "text":
                rich.append(text_part(str(piece.get("text") or "")))
            elif kind == "tool_reference":
                rich.append(text_part(json.dumps(piece, ensure_ascii=False)))
        item["output"] = rich if rich else json.dumps(content, ensure_ascii=False)
    elif isinstance(content, dict):
        kind = content.get("type")
        image = image_part(content.get("source")) if kind == "image" else None
        if image is not None:
            item["output"] = [image]
        elif kind == "document":
            item["output"] = tool_result_document(content)
        else:
            item["output"] = json.dumps(content, ensure_ascii=False)
    else:
        item["output"] = "" if content is None else str(content)
    return item


def _function_tool(tool: Mapping[str, Any], names: Mapping[str, str]) -> dict[str, Any]:
    found = {
        k: v for k, v in tool.items() if k not in ("input_schema", "cache_control", "defer_loading")
    }
    found["type"] = "function"
    name = str(tool.get("name") or "")
    found["name"] = names.get(name, shorten_name(name))
    found["parameters"] = normalize_parameters(tool.get("input_schema"))
    if tool.get("strict") is not True:
        found["strict"] = False
    return found


def _tools(
    body: Mapping[str, Any], out: dict[str, Any], names: Mapping[str, str], dropped: list[str]
) -> None:
    tools = body.get("tools")
    server_names: set[str] = set()
    if isinstance(tools, list):
        converted = []
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            if _SERVER_TOOL.match(str(tool.get("type") or "")):
                server_names.add(str(tool.get("name") or ""))
                dropped.append(f"server tool {tool.get('type')}")
                continue
            if tool.get("defer_loading"):
                dropped.append(f"defer_loading on {tool.get('name')}")
            converted.append(_function_tool(tool, names))
        out["tools"] = converted
    choice = body.get("tool_choice")
    if choice is not None:
        out["tool_choice"] = _tool_choice(choice, names, server_names, dropped)
        if isinstance(choice, dict) and "disable_parallel_tool_use" in choice:
            out["parallel_tool_calls"] = not bool(choice["disable_parallel_tool_use"])


def _tool_choice(
    choice: Any, names: Mapping[str, str], server_names: set[str], dropped: list[str]
) -> Any:
    kind = choice.get("type") if isinstance(choice, dict) else choice
    if kind == "any":
        return "required"
    if kind == "none":
        return "none"
    if kind == "tool" and isinstance(choice, dict):
        name = str(choice.get("name") or "")
        if name in server_names:
            dropped.append(f"tool_choice of server tool {name}")
            return "auto"
        short = names.get(name, shorten_name(name))
        return {"type": "function", "name": short} if short else "auto"
    return "auto"


def _reasoning(body: Mapping[str, Any], out: dict[str, Any]) -> None:
    config = body.get("output_config")
    effort = ""
    if isinstance(config, dict) and isinstance(config.get("effort"), str):
        effort = config["effort"].strip().lower()
    thinking = body.get("thinking")
    level = "medium"
    if isinstance(thinking, dict):
        kind = thinking.get("type")
        if kind == "enabled":
            budget = thinking.get("budget_tokens")
            if isinstance(budget, int) and not isinstance(budget, bool):
                level = _effort_for_budget(budget) or level
        elif kind in ("adaptive", "auto"):
            level = effort or "xhigh"
        elif kind == "disabled":
            level = "none"
    elif thinking is None and effort:
        level = effort
    if "thinking" in body or effort:
        out["reasoning"] = {"effort": level}


def _text_format(body: Mapping[str, Any], out: dict[str, Any]) -> None:
    config = body.get("output_config")
    found = config.get("format") if isinstance(config, dict) else None
    if not (
        isinstance(found, dict)
        and found.get("type") == "json_schema"
        and isinstance(found.get("schema"), dict)
    ):
        return
    # The same rule as OpenAIBackend.body: strict only where strict mode can hold the schema
    # (every object closed, every property required); otherwise the gateway validates.
    strict = found.get("strict") is not False and strict_compatible(found["schema"])
    out["text"] = {
        "format": {
            "type": "json_schema",
            "name": found.get("name") or "structured_output",
            "strict": strict,
            "schema": found["schema"],
        }
    }


# --- the answer, whole -------------------------------------------------------------------
def usage_of(usage: Any) -> dict[str, int]:
    """Input tokens net of cache reads and writes, as the messages format counts them."""
    if not isinstance(usage, dict):
        return {"input_tokens": 0, "output_tokens": 0}
    details = usage.get("input_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0
    written = 0
    if isinstance(details, dict):
        written = int(details.get("cache_write_tokens") or 0)
        if written <= 0:
            written = int(details.get("cache_creation_tokens") or 0)
    input_tokens = max(int(usage.get("input_tokens") or 0) - max(cached, 0) - max(written, 0), 0)
    found = {"input_tokens": input_tokens, "output_tokens": int(usage.get("output_tokens") or 0)}
    if cached > 0:
        found["cache_read_input_tokens"] = cached
    if written > 0:
        found["cache_creation_input_tokens"] = written
    reasoning = (usage.get("output_tokens_details") or {}).get("reasoning_tokens")
    if isinstance(reasoning, int | float) and not isinstance(reasoning, bool) and reasoning >= 0:
        found_details = {"thinking_tokens": int(min(reasoning, max(found["output_tokens"], 0)))}
        found["output_tokens_details"] = found_details  # type: ignore[assignment]
    return found


def stop_reason_of(response: Mapping[str, Any]) -> str:
    reason = response.get("stop_reason")
    if isinstance(reason, str) and reason:
        if reason == "stop" and response.get("stop_sequence"):
            return "stop_sequence"
        return reason
    details = response.get("incomplete_details")
    if isinstance(details, dict) and details.get("reason"):
        return str(details["reason"])
    return "stop_sequence" if response.get("stop_sequence") else ""


def map_stop_reason(reason: str, tool_call: bool) -> str:
    if tool_call:
        return "tool_use"
    if reason in ("max_tokens", "max_output_tokens"):
        return "max_tokens"
    if reason in (
        "end_turn",
        "stop_sequence",
        "pause_turn",
        "refusal",
        "model_context_window_exceeded",
    ):
        return reason
    if reason == "content_filter":
        return "refusal"
    return "end_turn"


def reasoning_text(item: Mapping[str, Any]) -> str:
    def joined(value: Any) -> str:
        if isinstance(value, list):
            return "".join(
                str(p.get("text"))
                if isinstance(p, dict) and "text" in p
                else (p if isinstance(p, str) else json.dumps(p))
                for p in value
            )
        return "" if value is None else str(value)

    return joined(item.get("summary")) or joined(item.get("content"))


def convert_response(body: Mapping[str, Any], state: RequestState | None) -> dict[str, Any]:
    """A messages answer from a Responses answer (the body itself, or a terminal event)."""
    response = (
        body.get("response")
        if body.get("type") in ("response.completed", "response.incomplete")
        else body
    )
    if not isinstance(response, dict):
        response = {}
    names = state.short_to_original if state else {}
    out: dict[str, Any] = {
        "id": response.get("id", ""),
        "type": "message",
        "role": "assistant",
        "model": response.get("model", ""),
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": usage_of(response.get("usage")),
    }
    tool_call = False
    for item in response.get("output") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "reasoning":
            text, signature = reasoning_text(item), item.get("encrypted_content") or ""
            if text or signature:
                block: dict[str, Any] = {"type": "thinking", "thinking": text}
                if signature:
                    block["signature"] = signature
                out["content"].append(block)
        elif kind == "message":
            content = item.get("content")
            pieces = content if isinstance(content, list) else [content]
            for part in pieces:
                if isinstance(part, str) and part:
                    out["content"].append({"type": "text", "text": part})
                if not isinstance(part, dict) or part.get("type") not in ("output_text", "refusal"):
                    continue
                text = part.get("text") or ""
                if part.get("type") == "refusal" and part.get("refusal"):
                    text = part["refusal"]
                if text:
                    out["content"].append({"type": "text", "text": text})
        elif kind == "function_call":
            tool_call = True
            arguments: Any = {}
            try:
                parsed = json.loads(item.get("arguments") or "")
                if isinstance(parsed, dict):
                    arguments = parsed
            except (TypeError, json.JSONDecodeError):
                pass
            name = str(item.get("name") or "")
            out["content"].append(
                {
                    "type": "tool_use",
                    "id": shorten_id(sanitize_id(str(item.get("call_id") or ""))),
                    "name": names.get(name, name),
                    "input": arguments,
                }
            )
    out["stop_reason"] = map_stop_reason(stop_reason_of(response), tool_call)
    if response.get("stop_sequence"):
        out["stop_sequence"] = response["stop_sequence"]
    return out


# --- the answer, streamed ----------------------------------------------------------------
_POLICY = {
    "bio_policy": "This content was flagged for possible biological risk.",
    "cyber_policy": "This request has been flagged for possible cybersecurity risk.",
    "cyber_policy_violation": "This request has been flagged for possible cybersecurity risk.",
    "misalignment_policy_violation": (
        "This request was blocked due to a misalignment policy violation."
    ),
    "invalid_prompt": "Invalid request.",
}
_INVALID_CODES = frozenset(
    {
        "cyber_policy",
        "cyber_policy_violation",
        "bio_policy",
        "misalignment_policy_violation",
        "invalid_prompt",
        "content_policy_violation",
        "image_content_policy_violation",
    }
)


_FAILED = "the upstream response failed"


def stream_error(event: Mapping[str, Any]) -> dict[str, Any]:
    error = event.get("error") if isinstance(event.get("error"), dict) else {}
    assert isinstance(error, dict)
    kind = str(error.get("type") or "").strip() or str(event.get("error_type") or "").strip()
    kind = kind or "api_error"
    code = str(error.get("code") or "").strip()
    message = str(error.get("message") or "").strip() or str(event.get("message") or "").strip()
    if not message:
        message = _POLICY.get(code.lower(), code)
    message = message or kind
    if code.lower() in _INVALID_CODES or kind == "invalid_request":
        kind = "invalid_request_error"
    return {"type": "error", "error": {"type": kind, "message": message}}


@dataclass
class _Call:
    call_id: str = ""
    name: str = ""
    index: int = -1
    arguments: str = ""
    emitted: int = 0
    had_delta: bool = False
    initial_empty: bool = False
    started: bool = False
    done: bool = False
    closed: bool = False


@dataclass
class _Stream:
    """Where one streamed answer is: open blocks, their index, the calls still arriving."""

    names: Mapping[str, str]
    index: int = 0
    text_open: bool = False
    has_text_delta: bool = False
    thinking_open: bool = False
    signature: str = ""
    summary_seen: bool = False
    emitted_tool_use: bool = False
    calls: dict[str, _Call] = field(default_factory=dict)
    queue: list[_Call] = field(default_factory=list)
    active: _Call | None = None
    last: _Call | None = None
    deferred: list[dict[str, Any]] = field(default_factory=list)

    # --- blocks ----------------------------------------------------------------------
    def start_text(self) -> list[SseEvent]:
        if self.text_open:
            return []
        self.text_open = True
        return [
            _ev(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": self.index,
                    "content_block": {"type": "text", "text": ""},
                },
            )
        ]

    def stop_text(self) -> list[SseEvent]:
        if not self.text_open:
            return []
        self.text_open = False
        event = _ev("content_block_stop", {"type": "content_block_stop", "index": self.index})
        self.index += 1
        return [event]

    def start_thinking(self) -> list[SseEvent]:
        if self.thinking_open:
            return []
        self.thinking_open = True
        return [
            _ev(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": self.index,
                    "content_block": {"type": "thinking", "thinking": ""},
                },
            )
        ]

    def thinking_delta(self, text: str) -> list[SseEvent]:
        if not text:
            return []
        return [
            _ev(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": self.index,
                    "delta": {"type": "thinking_delta", "thinking": text},
                },
            )
        ]

    def stop_thinking(self) -> list[SseEvent]:
        if not self.thinking_open:
            return []
        out = []
        if self.signature:
            out.append(
                _ev(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": self.index,
                        "delta": {"type": "signature_delta", "signature": self.signature},
                    },
                )
            )
            self.signature = ""
        out.append(_ev("content_block_stop", {"type": "content_block_stop", "index": self.index}))
        self.index += 1
        self.thinking_open = False
        return out

    def signature_only(self) -> list[SseEvent]:
        if not self.signature:
            return []
        return self.start_thinking() + self.stop_thinking()

    # --- function calls --------------------------------------------------------------
    @staticmethod
    def keys(event: Mapping[str, Any], item: Mapping[str, Any]) -> list[str]:
        found: list[str] = []
        for key in (
            f"output:{json.dumps(event['output_index'])}" if "output_index" in event else "",
            f"call:{item['call_id']}" if item.get("call_id") else "",
            f"call:{event['call_id']}" if event.get("call_id") else "",
            f"item:{item['id']}" if item.get("id") else "",
            f"item:{event['item_id']}" if event.get("item_id") else "",
        ):
            if key and key not in found:
                found.append(key)
        return found

    def find(self, keys: list[str]) -> _Call | None:
        return next((self.calls[k] for k in keys if k in self.calls), None)

    def for_event(self, event: Mapping[str, Any], item: Mapping[str, Any]) -> _Call | None:
        keys = self.keys(event, item)
        return self.find(keys) if keys else self.last

    def record(self, event: Mapping[str, Any], item: Mapping[str, Any]) -> _Call:
        keys = self.keys(event, item)
        call = self.find(keys)
        if call is None:
            call = _Call()
            self.queue.append(call)
        for key in keys:
            self.calls[key] = call
        self.last = call
        return call

    def identify(self, call: _Call, event: Mapping[str, Any], item: Mapping[str, Any]) -> None:
        if item.get("call_id"):
            call.call_id = str(item["call_id"])
        if item.get("name"):
            call.name = str(item["name"])
        for key in self.keys(event, item):
            self.calls[key] = call

    @staticmethod
    def arguments(call: _Call, text: str, delta: bool) -> None:
        if not text:
            return
        if delta:
            call.arguments += text
            call.had_delta = True
        elif not call.had_delta or text.startswith(call.arguments):
            call.arguments = text

    def buffered(self, call: _Call) -> list[SseEvent]:
        if self.active is not call or not call.started or call.closed:
            return []
        if call.emitted >= len(call.arguments):
            return []
        piece = call.arguments[call.emitted :]
        call.emitted = len(call.arguments)
        return [_json_delta(piece, call.index)]

    def drain(self) -> list[SseEvent]:
        out: list[SseEvent] = []
        while True:
            active = self.active
            if active is not None:
                out += self.buffered(active)
                if not active.done:
                    return out
                out.append(
                    _ev("content_block_stop", {"type": "content_block_stop", "index": active.index})
                )
                self.index = max(self.index, active.index + 1)
                active.closed = True
                self.active = None
                if active in self.queue:
                    self.queue.remove(active)
            while self.queue and self.queue[0].closed:
                self.queue.pop(0)
            if not self.queue or not self.queue[0].name:
                return out
            call = self.queue[0]
            call.index = self.index
            out.append(
                _ev(
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": call.index,
                        "content_block": {
                            "type": "tool_use",
                            "id": shorten_id(sanitize_id(call.call_id)),
                            "name": self.names.get(call.name, call.name),
                            "input": {},
                        },
                    },
                )
            )
            if call.initial_empty:
                out.append(_json_delta("", call.index))
            call.started = True
            self.active = call
            self.emitted_tool_use = True
            out += self.buffered(call)

    def abort(self) -> list[SseEvent]:
        """Close a tool_use block left open and forget every call still pending."""
        out: list[SseEvent] = []
        active = self.active
        if active is not None and active.started and not active.closed:
            out.append(
                _ev("content_block_stop", {"type": "content_block_stop", "index": active.index})
            )
            self.index = max(self.index, active.index + 1)
            active.closed = True
        self.calls.clear()
        self.queue = []
        self.active = None
        self.last = None
        self.deferred = []
        return out

    def terminal_calls(self, response: Mapping[str, Any]) -> list[SseEvent]:
        for position, item in enumerate(response.get("output") or []):
            if not isinstance(item, dict) or item.get("type") != "function_call":
                continue
            keys = self.keys({}, item)
            for extra in (
                f"output:{json.dumps(item['output_index'])}" if "output_index" in item else "",
                f"output:{position}",
            ):
                if extra and extra not in keys:
                    keys.append(extra)
            call = self.find(keys)
            if call is None:
                call = _Call()
                self.queue.append(call)
            for key in keys:
                self.calls[key] = call
            self.identify(call, {}, item)
            self.arguments(call, str(item.get("arguments") or ""), False)
            call.done = True
        kept = []
        for call in self.queue:
            if call.closed:
                continue
            if not call.name:
                call.closed = True
                continue
            call.done = True
            kept.append(call)
        self.queue = kept
        out = self.drain()
        self.calls.clear()
        self.queue = []
        self.active = None
        self.last = None
        return out


def _ev(name: str, data: Mapping[str, Any]) -> SseEvent:
    return SseEvent(name, json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def _json_delta(partial: str, index: int) -> SseEvent:
    return _ev(
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": index,
            "delta": {"type": "input_json_delta", "partial_json": partial},
        },
    )


def _deferrable(kind: str, event: Mapping[str, Any]) -> bool:
    if kind in (
        "error",
        "response.completed",
        "response.incomplete",
        "response.failed",
        "response.function_call_arguments.delta",
        "response.function_call_arguments.done",
    ):
        return False
    if kind in ("response.output_item.added", "response.output_item.done"):
        item = event.get("item")
        return not (isinstance(item, dict) and item.get("type") == "function_call")
    return True


def convert_event(event: Mapping[str, Any], s: _Stream) -> list[SseEvent]:
    """The messages events for one Responses event. A content event that arrives while a
    function call is still open waits until the call closes, so blocks never interleave."""
    kind = str(event.get("type") or "")
    if s.active is not None and _deferrable(kind, event):
        s.deferred.append(dict(event))
        return []
    out: list[SseEvent] = []
    item = event.get("item") if isinstance(event.get("item"), dict) else {}
    assert isinstance(item, dict)
    item_kind = item.get("type")
    if kind == "error":
        out.append(_ev("error", stream_error(event)))
    elif kind == "response.created":
        response = event.get("response") or {}
        out.append(
            _ev(
                "message_start",
                {
                    "type": "message_start",
                    "message": {
                        "id": response.get("id", ""),
                        "type": "message",
                        "role": "assistant",
                        "model": response.get("model", ""),
                        "stop_sequence": None,
                        "usage": {"input_tokens": 0, "output_tokens": 0},
                        "content": [],
                        "stop_reason": None,
                    },
                },
            )
        )
    elif kind == "response.reasoning_summary_part.added":
        out += s.stop_text()
        if s.thinking_open:
            out += s.thinking_delta(SUMMARY_SEPARATOR)
        else:
            out += s.start_thinking()
        s.summary_seen = True
    elif kind in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
        out += s.stop_text() + s.start_thinking() + s.thinking_delta(str(event.get("delta") or ""))
        s.summary_seen = True
    elif kind == "response.content_part.added":
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        assert isinstance(part, dict)
        out += s.stop_thinking()
        if part.get("type") in ("output_text", "refusal"):
            out += s.start_text()
    elif kind in ("response.output_text.delta", "response.refusal.delta"):
        text = str(event.get("delta") or "")
        if text:
            s.has_text_delta = True
        out += s.stop_thinking() + s.start_text()
        out.append(
            _ev(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": s.index,
                    "delta": {"type": "text_delta", "text": text},
                },
            )
        )
    elif kind == "response.content_part.done":
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        assert isinstance(part, dict)
        if part.get("type") in ("output_text", "refusal"):
            out += s.stop_text()
    elif kind in ("response.completed", "response.incomplete"):
        response = event.get("response") if isinstance(event.get("response"), dict) else {}
        assert isinstance(response, dict)
        out += s.stop_thinking() + s.stop_text()
        out += s.terminal_calls(response)
        out += _replay(s)
        out += s.stop_thinking() + s.stop_text()
        delta: dict[str, Any] = {
            "stop_reason": map_stop_reason(stop_reason_of(response), s.emitted_tool_use),
            "stop_sequence": response.get("stop_sequence") or None,
        }
        out.append(
            _ev(
                "message_delta",
                {"type": "message_delta", "delta": delta, "usage": usage_of(response.get("usage"))},
            )
        )
        out.append(_ev("message_stop", {"type": "message_stop"}))
    elif kind == "response.failed":
        # No message_delta, no message_stop: the open blocks are closed and the stream
        # ends in an error event, so a client never takes a cut answer for a whole one.
        response = event.get("response") if isinstance(event.get("response"), dict) else {}
        assert isinstance(response, dict)
        out += s.stop_thinking() + s.stop_text() + s.abort()
        found = response.get("error") if isinstance(response.get("error"), dict) else None
        out.append(_ev("error", stream_error({"error": found or {"message": _FAILED}})))
        return out
    elif kind == "response.output_item.added":
        if item_kind == "message":
            out += s.stop_thinking() + s.stop_text()
            s.has_text_delta = False
        elif item_kind == "function_call":
            out += s.stop_thinking() + s.stop_text()
            call = s.record(event, item)
            s.identify(call, event, item)
            if call.name:
                call.initial_empty = True
            out += s.drain()
        elif item_kind == "reasoning":
            out += s.stop_text() + s.stop_thinking()
            s.summary_seen = False
            # The snapshot here is not the final value: kept only as a fallback.
            s.signature = str(item.get("encrypted_content") or "")
    elif kind == "response.output_item.done":
        if item_kind == "message":
            had_delta, s.has_text_delta = s.has_text_delta, False
            if had_delta:
                return out
            text = "".join(
                (p.get("refusal") or p.get("text") or "")
                if p.get("type") == "refusal"
                else str(p.get("text") or "")
                for p in item.get("content") or []
                if isinstance(p, dict) and p.get("type") in ("output_text", "refusal")
            )
            if text:
                out += s.stop_thinking() + s.start_text()
                out.append(
                    _ev(
                        "content_block_delta",
                        {
                            "type": "content_block_delta",
                            "index": s.index,
                            "delta": {"type": "text_delta", "text": text},
                        },
                    )
                )
                out += s.stop_text()
        elif item_kind == "function_call":
            out += s.stop_thinking() + s.stop_text()
            call = s.for_event(event, item) or s.record(event, item)
            s.identify(call, event, item)
            s.arguments(call, str(item.get("arguments") or ""), False)
            call.done = True
            out += s.drain()
        elif item_kind == "reasoning":
            out += s.stop_text()
            if item.get("encrypted_content"):
                s.signature = str(item["encrypted_content"])
            if not s.summary_seen:
                text = reasoning_text(item)
                if text:
                    out += s.start_thinking() + s.thinking_delta(text)
                    s.summary_seen = True
            out += s.stop_thinking() if s.summary_seen else s.signature_only()
            s.signature = ""
            s.summary_seen = False
    elif kind in (
        "response.function_call_arguments.delta",
        "response.function_call_arguments.done",
    ):
        call = s.for_event(event, {}) or s.record(event, {})
        delta_kind = kind.endswith(".delta")
        s.arguments(call, str(event.get("delta" if delta_kind else "arguments") or ""), delta_kind)
        out += s.buffered(call)
    return out + _replay_if_idle(s)


def _replay(s: _Stream) -> list[SseEvent]:
    events, s.deferred = s.deferred, []
    out: list[SseEvent] = []
    for event in events:
        out += convert_event(event, s)
    return out


def _replay_if_idle(s: _Stream) -> list[SseEvent]:
    return _replay(s) if not s.queue and s.deferred else []


def convert_stream(events: Iterable[SseEvent], state: RequestState | None) -> Iterator[SseEvent]:
    s = _Stream(state.short_to_original if state else {})
    for event in events:
        try:
            data = json.loads(event.data)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            yield from convert_event(data, s)


# --- the port ----------------------------------------------------------------------------
_ERROR_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
    500: "api_error",
    503: "overloaded_error",
}


class MessagesToResponses:
    source = "messages"
    target = "responses"

    def request(
        self, body: Mapping[str, Any], headers: Mapping[str, str], model: str
    ) -> Translated:
        converted, dropped, state = convert_request(body, headers, model)
        return Translated(converted, tuple(dropped), state)

    def stream(self, events: Iterable[SseEvent], state: Any) -> Iterator[SseEvent]:
        return convert_stream(events, state if isinstance(state, RequestState) else None)

    def response(self, body: Mapping[str, Any], state: Any) -> dict[str, Any]:
        return convert_response(body, state if isinstance(state, RequestState) else None)

    def error(self, status: int, body: bytes) -> dict[str, Any]:
        """The upstream's message kept word for word, in the messages error shape."""
        message = body.decode("utf-8", errors="replace").strip()
        kind = _ERROR_TYPES.get(status, "api_error" if status >= 500 else "invalid_request_error")
        try:
            found = json.loads(message)
        except json.JSONDecodeError:
            found = None
        if isinstance(found, dict) and isinstance(found.get("error"), dict):
            message = str(found["error"].get("message") or message)
        return {"type": "error", "error": {"type": kind, "message": message or f"HTTP {status}"}}


TRANSLATOR = MessagesToResponses()
