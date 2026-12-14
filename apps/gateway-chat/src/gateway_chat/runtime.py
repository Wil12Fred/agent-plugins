"""The gateway-chat worker runtime: a keyed session that is a stored conversation.

There is no agent process. A session is its history, kept in the directory its caller gives
each key; a turn is one ``POST /v1/chat`` with the profile's instructions as ``system``, the
history's window, the new message and the caller's schema. The gateway constrains and
validates the answer and streams it; its events are relayed as they come.

Plugged in by an entry point, whose port it satisfies structurally (it imports nothing of the
caller's). It answers keyed sessions only: delivering a prompt to it as to a route's worker is
refused, and there is never anything to start, inspect or restart.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from logging import getLogger
from typing import Any

from opscore.errors import ConfigError

from gateway_chat import history as history_mod
from gateway_chat import spec as spec_mod
from gateway_chat.client import Failure, Gateway
from gateway_chat.spec import ChatSpec

Record = Mapping[str, Any]
Emit = Callable[[str, Mapping[str, Any]], None]
_log = getLogger(__name__)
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

    def switch(self, spec: ChatSpec, record: Record, transcript: str, home: Any) -> Record | None:
        """Make the stored conversation ``transcript`` this key's current one; ``None`` when
        the key has no such conversation. The previous one stays stored, addressable by id.
        ``""``: no current one, so the next message starts a new conversation."""
        if not transcript:
            return {**record, "conversation_id": ""}
        if not history_mod.exists(home, transcript):
            return None
        return {**record, "conversation_id": transcript}

    # --- the keyed turn ------------------------------------------------------------
    def forget(self, spec: ChatSpec, record: Record, home: Any) -> None:
        """Nothing more to delete: every conversation is a file under ``home``."""

    def converse(self, spec: ChatSpec, record: Record, exchange: Any, emit: Emit) -> Answer:
        """One message: the gateway's turn, relayed; the history kept when it answered."""
        home = exchange.home
        try:
            kept = history_mod.load(home, str(record.get("conversation_id") or ""))
            instructions = spec.instructions_file.read_text(encoding="utf-8")
            gateway = self.connect(spec)
        except (OSError, ConfigError) as exc:
            return Answer(error="upstream", message=str(exc))
        said = content(exchange.text, exchange.context)
        body: dict[str, Any] = {
            "profile": spec.gateway_profile,
            "system": kept.system(instructions),
            "messages": [*kept.window(), {"role": "user", "content": said}],
            "schema": dict(exchange.schema),
            "stream": True,
            "metadata": {"conversation_id": kept.conversation_id, "session": spec.session},
        }
        if spec.max_tokens:
            body["max_tokens"] = spec.max_tokens
        record_now = {"conversation_id": kept.conversation_id}
        started = False

        def start(model: str = "") -> None:
            nonlocal started
            if not started:
                started = True
                found = {"session_id": kept.conversation_id, "resumed": kept.resumed}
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
                    return Answer(
                        record_now,
                        error=str(data.get("code") or "upstream"),
                        message=str(data.get("message") or ""),
                        retryable=bool(data.get("retryable", False)),
                        session_id=kept.conversation_id,
                        resumed=kept.resumed,
                    )
                elif name == "done":
                    start()
                    output = data.get("output")
                    text = str(data.get("text") or "")
                    answer_text = json.dumps(output, ensure_ascii=False) if output else text
                    self._keep(spec, gateway, kept.with_turn(exchange.text, answer_text), home)
                    return Answer(
                        record_now,
                        output=output,
                        text=text,
                        stop_reason=str(data.get("stop_reason") or ""),
                        session_id=kept.conversation_id,
                        resumed=kept.resumed,
                    )
        except Failure as exc:
            return Answer(
                record_now,
                error=exc.code,
                message=exc.message,
                retryable=exc.retryable,
                session_id=kept.conversation_id,
                resumed=kept.resumed,
            )
        return Answer(
            record_now,
            error="upstream",
            message="the gateway's stream ended without an answer",
            retryable=True,
            session_id=kept.conversation_id,
            resumed=kept.resumed,
        )

    def _keep(self, spec: ChatSpec, gateway: Gateway, kept: history_mod.History, home: Any) -> None:
        """Store the turn; fold what left the window into the summary first, when it can."""
        older = kept.overflow()
        if older:
            try:
                summary = gateway.summarise(spec.gateway_profile, kept.summary, list(older))
                kept = kept.folded(summary, len(older))
            except Failure as exc:
                _log.warning(
                    "%s: the summary was not updated (%s); kept for later", spec.session, exc
                )
        try:
            history_mod.save(home, kept.bounded())
        except OSError as exc:
            # The answer exists and is sent; only its memory is lost, and that is said.
            _log.error("%s: the conversation could not be stored: %s", spec.session, exc)


RUNTIME = GatewayChatRuntime()
