"""The gateway-chat worker runtime: a local model as an engine of keyed sessions.

There is no agent process and **nothing is remembered here**: a turn is one ``POST /v1/chat``
with the profile's instructions as ``system``, what the application says was said before, the
new message and the caller's schema. The gateway constrains and validates the answer and
streams it; its events are relayed as they come.

Plugged in by an entry point, whose port it satisfies structurally (it imports nothing of the
caller's). It answers keyed sessions only: delivering a prompt to it as to a route's worker is
refused, and there is never anything to start, inspect or restart.
"""

from __future__ import annotations

import functools
import json
import os
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from opscore.errors import ConfigError

from gateway_chat import spec as spec_mod
from gateway_chat.client import Failure, Gateway
from gateway_chat.spec import ChatSpec

Record = Mapping[str, Any]
Emit = Callable[[str, Mapping[str, Any]], None]
RELAYED = frozenset({"status", "text.delta", "json.delta", "usage"})
"""The gateway's events passed on unchanged (``status``: contract v1.1, the stage a slow
answer is in); ``start``, ``done`` and ``error`` are the caller's to send."""


@dataclass(frozen=True)
class Outcome:
    """The port's own shape, field for field."""

    action: str
    reason: str = ""
    record: Record | None = None
    launched: bool = False
    warnings: tuple[str, ...] = ()
    advice: str = ""
    steps: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.action not in ("conflict", "error")

    @property
    def delivered(self) -> bool:
        return self.ok and self.action not in ("busy", "idle")


@dataclass(frozen=True)
class Answer:
    """The port's own shape, field for field."""

    record: Record | None = None
    output: Any = None
    session_id: str = ""
    resumed: bool = False
    error: str = ""
    message: str = ""
    retryable: bool = False
    text: str = ""
    stop_reason: str = ""


def _count(value: Any) -> int | None:
    """``value`` when it is a token count (a whole number, not negative), else ``None``."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def with_context(usage: Any) -> Any:
    """The gateway's ``usage``, with ``context_tokens`` (for the caller: the size of the context
    the model saw on this turn) when the gateway predates its contract v1.2: every turn sends
    the whole window, so its input and output are that context."""
    if not isinstance(usage, Mapping) or "context_tokens" in usage:
        return usage
    given, taken = _count(usage.get("input_tokens")), _count(usage.get("output_tokens"))
    # No counts at all (a v1.2 gateway whose backend reported none sends 0/0 and no
    # context_tokens): unknown, never "0 tokens in context".
    if given is None or taken is None or given + taken == 0:
        return usage
    return {**usage, "context_tokens": given + taken}


def content(text: str, context: Any) -> str:
    """The user's message as the model reads it: the text, then the application's context."""
    if context is None:
        return text
    block = json.dumps(context, ensure_ascii=False, sort_keys=True)
    return f"{text}\n\nContext (JSON, from the application):\n{block}"


def gateway_of(spec: ChatSpec, environ: Mapping[str, str] | None = None) -> Gateway:
    """The gateway of ``spec``, with its key read now; refuses when the variable is unset."""
    values = os.environ if environ is None else environ
    key = values.get(spec.gateway_key_env, "").strip()
    if not key:
        raise ConfigError(
            f"{spec.gateway_key_env} is not set: the gateway key of {spec.session!r}",
            detail=f"export {spec.gateway_key_env} with the key the gateway was started with",
        )
    return Gateway(spec.gateway_url, key)


class GatewayChatRuntime:
    """The worker port, for conversations held here and answered by a model gateway."""

    key = "gateway-chat"

    def __init__(
        self,
        connect: Callable[[ChatSpec], Gateway] = gateway_of,
        connect_url: Callable[[str, str], Gateway] = Gateway,
    ) -> None:
        self.connect = connect
        """How a turn reaches its gateway: a test's seam."""
        self.connect_url = connect_url
        """How :meth:`models` reaches a gateway by address and key: a test's seam."""

    def parse(self, raw: Mapping[str, Any], where: str) -> tuple[ChatSpec, list[str]]:
        return spec_mod.parse(raw, where)

    def keys(self) -> frozenset[str]:
        return spec_mod.KEYS

    def summary(self, spec: ChatSpec) -> dict[str, Any]:
        return spec.summary()

    def same(self, one: ChatSpec, other: ChatSpec) -> bool:
        return one == other

    def deliver(self, spec: ChatSpec, record: Record, prompt: str, *, recent: bool) -> Outcome:
        return Outcome(
            "error",
            f"{spec.session!r} answers keyed sessions only: it has no process to hand work to",
            advice="give its profile keyed = true and talk to it through a channel's keys",
        )

    def ensure(self, spec: ChatSpec, record: Record, *, recent: bool) -> Outcome:
        return Outcome("idle", "nothing runs between turns")

    def inspect(self, spec: ChatSpec, record: Record) -> Outcome:
        return Outcome("idle", "nothing runs between turns")

    def restart(self, spec: ChatSpec, record: Record, *, wait: float) -> Outcome:
        return Outcome("error", "nothing runs between turns: there is nothing to restart")

    def restartable(self, spec: ChatSpec) -> bool:
        return False

    def doctor(self, specs: Sequence[ChatSpec]) -> dict[str, Any]:
        return {"sessions": [s.session for s in specs], "problems": []}

    def owns(self, record: Record, sid: str) -> bool:
        return bool(sid) and record.get("conversation_id") == sid

    def session_of(self, spec: ChatSpec, record: Record) -> str | None:
        return str(record.get("conversation_id") or "") or None

    sessions = False
    """Nothing is kept here: whoever runs it may keep its conversations elsewhere."""

    model_key = "gateway_profile"
    """A model of :meth:`models` is a gateway profile."""

    def models(self, keys: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """The gateway's profiles (``GET /v1/health``), each available when its backend can
        force a schema. ``keys`` must hold ``gateway_url`` and ``gateway_key_env``; raises,
        saying why, when the gateway cannot be asked."""
        keys = keys or {}
        url, variable = keys.get("gateway_url"), keys.get("gateway_key_env")
        if not isinstance(url, str) or not isinstance(variable, str) or not url or not variable:
            raise ConfigError("no gateway to ask: a profile's gateway_url and gateway_key_env")
        key = os.environ.get(variable, "").strip()
        if not key:
            raise ConfigError(f"{variable} is not set: the gateway key")
        try:
            found = self.connect_url(url.rstrip("/"), key).health()
        except Failure as exc:
            raise RuntimeError(f"gateway unreachable: {exc.message}") from None
        rows = []
        for one in found.get("profiles") or []:
            if not isinstance(one, Mapping) or not one.get("name"):
                continue
            structured = bool(one.get("structured"))
            model = str(one.get("model") or "")
            window = one.get("context_window")
            rows.append(
                {
                    "id": str(one["name"]),
                    "label": f"{one['name']} ({model})" if model else str(one["name"]),
                    "available": bool(found.get("ok", True)) and structured,
                    "reason": "" if structured else "its backend cannot force a schema",
                    # Gateway contract v1.2: the model's window as its backend runs it.
                    "context_window": _count(window) or None,
                }
            )
        return rows

    def switch(self, spec: ChatSpec, record: Record, transcript: str) -> Record | None:
        """Make an earlier conversation of this key its current one; ``None`` when it never had
        it. ``""``: no current one, so the next message starts a new conversation."""
        known = _known(record)
        if transcript and transcript not in known:
            return None
        return {"conversation_id": transcript, "transcripts": known}

    # --- the keyed turn ------------------------------------------------------------
    def forget(self, spec: ChatSpec, record: Record) -> None:
        """Nothing to delete: a conversation is only ever the application's."""

    def converse(self, spec: ChatSpec, record: Record, exchange: Any, emit: Emit) -> Answer:
        """One message: the gateway's turn, relayed.

        A conversation that goes on needs the application's ``history``. Without it the model
        would answer as if nothing had been said, and nobody would notice: it is refused."""
        current = str(record.get("conversation_id") or "")
        resumed = bool(current)
        ident = current or str(uuid.uuid4())
        answer = functools.partial(Answer, session_id=ident, resumed=resumed)
        if resumed and exchange.history is None:
            return answer(
                error="invalid_request",
                message="this engine remembers nothing: send `history` with every message of a "
                "conversation that goes on ([] when there is none)",
            )
        try:
            instructions = spec.instructions_file.read_text(encoding="utf-8")
            gateway = self.connect(spec)
        except (OSError, ConfigError) as exc:
            return answer(error="upstream", message=str(exc))
        said = content(exchange.text, exchange.context)
        body: dict[str, Any] = {
            "profile": spec.gateway_profile,
            "system": instructions,
            "messages": [*map(dict, exchange.history or ()), {"role": "user", "content": said}],
            "schema": dict(exchange.schema),
            "stream": True,
        }
        if spec.max_tokens:
            body["max_tokens"] = spec.max_tokens
        known = _known(record)
        kept = {
            "conversation_id": ident,
            "transcripts": known if ident in known else [*known, ident],
        }
        started = False

        def start(model: str = "") -> None:
            nonlocal started
            if not started:
                started = True
                found = {"session_id": ident, "resumed": resumed}
                emit("start", {**found, **({"model": model} if model else {})})

        try:
            for name, data in gateway.chat(body):
                if name == "start":
                    start(str(data.get("model") or ""))
                elif name in RELAYED:
                    start()
                    emit(name, with_context(data) if name == "usage" else data)
                elif name == "error":
                    start()
                    return answer(
                        error=str(data.get("code") or "upstream"),
                        message=str(data.get("message") or ""),
                        retryable=bool(data.get("retryable", False)),
                    )
                elif name == "done":
                    start()
                    return answer(
                        record=kept,
                        output=data.get("output"),
                        text=str(data.get("text") or ""),
                        stop_reason=str(data.get("stop_reason") or ""),
                    )
        except Failure as exc:
            return answer(error=exc.code, message=exc.message, retryable=exc.retryable)
        return answer(
            error="upstream",
            message="the gateway's stream ended without an answer",
            retryable=True,
        )


def _known(record: Record) -> list[str]:
    """Every conversation the key had here: ids only."""
    current = str(record.get("conversation_id") or "")
    known = [str(t) for t in record.get("transcripts") or [] if t]
    return known if not current or current in known else [*known, current]


RUNTIME = GatewayChatRuntime()
