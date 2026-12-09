"""The ports a backend or a translator package satisfies, structurally.

A backend package registers a :class:`BackendKind` under the entry point group
``model_gateway.backends``; a translator package registers a :class:`Translator` under
``model_gateway.translators``. Neither imports anything of the gateway at run time but these
types, and the gateway names neither: it finds them.

Two paths reach a backend:

* **a turn** (:meth:`Backend.turn`) - the gateway's own neutral request, used by ``/v1/chat``
  and ``/v1/tasks``. The backend maps a JSON Schema to its native mechanism and yields neutral
  :data:`Event` values; the gateway validates, retries and speaks the contract.
* **an exchange** (:meth:`Backend.send`) - a body already in one of the backend's wire
  ``formats``, forwarded as bytes. Used by the coding agent's frontend, directly when the
  backend speaks the client's format, through a :class:`Translator` otherwise.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from opscore import sse

FRONTEND_FORMAT = "messages"
"""The wire format the coding agent speaks, and the one the frontend serves."""


# --- the neutral turn ------------------------------------------------------------------
@dataclass(frozen=True)
class Message:
    role: str
    """``user`` or ``assistant``."""
    content: str


@dataclass(frozen=True)
class Turn:
    """One request to a model, in no vendor's shape."""

    model: str
    system: str
    messages: tuple[Message, ...]
    max_tokens: int
    schema: Mapping[str, Any] | None = field(default=None, hash=False)
    """A draft-07 JSON Schema the answer must match; the backend forces it natively."""


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class Stop:
    reason: str
    """``end``, ``max_tokens`` or ``refusal``."""


@dataclass(frozen=True)
class Status:
    """Which stage a slow answer is in (contract v1.1): ``loading`` (the model is not
    resident), ``prompt`` (resident, no token yet) or ``generating``. ``detail`` holds what
    the backend knows of it (``load_estimate_ms``, ``messages``, ``prompt_tokens``,
    ``tokens``, ``tokens_per_s``); the gateway adds ``model``, ``elapsed_ms`` and, for a
    schema answer, ``part``. A backend that cannot tell yields one ``prompt`` once it is
    answering, before its first delta."""

    stage: str
    detail: Mapping[str, Any] = field(default_factory=dict, hash=False)


@dataclass(frozen=True)
class Timings:
    """Where the time of one attempt went, as the backend measured it."""

    load_ms: int
    prompt_ms: int
    generate_ms: int


Event = TextDelta | Usage | Stop | Status | Timings


# --- the raw exchange ------------------------------------------------------------------
@dataclass(frozen=True)
class Exchange:
    """A body in one of the backend's wire formats."""

    format: str
    operation: str
    """``generate`` or ``count_tokens``."""
    body: bytes
    headers: Mapping[str, str]
    """The caller's headers worth forwarding (hop-by-hop and credentials removed)."""
    stream: bool
    query: str = ""


@dataclass(frozen=True)
class Reply:
    """What the backend answered, not yet read: ``chunks`` streams it, ``close`` frees it."""

    status: int
    headers: tuple[tuple[str, str], ...]
    chunks: Iterable[bytes]
    close: Callable[[], None] = lambda: None
    interrupt: Callable[[], None] = lambda: None
    """Safe from any thread while another reads ``chunks``: cuts the connection so a read
    blocked on a quiet upstream returns now; the reader then closes the reply itself."""

    def read(self) -> bytes:
        try:
            return b"".join(self.chunks)
        finally:
            self.close()


SseEvent = sse.SseEvent
"""One server-sent event, its data still text (:class:`opscore.sse.SseEvent`)."""


# --- failures a backend raises ---------------------------------------------------------
class Unreachable(Exception):
    """The backend did not answer (refused, timed out, name not resolved)."""


class UpstreamFailure(Exception):
    """The backend answered with a failure."""

    def __init__(self, message: str, *, status: int = 0, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


# --- configuration handed to a backend -------------------------------------------------
@dataclass(frozen=True)
class Budget:
    daily_usd: float
    mode: str
    """``soft`` (warn and log) or ``hard`` (refuse with ``budget``)."""


@dataclass(frozen=True)
class Prices:
    """Per million tokens, in the budget's currency."""

    input: float
    output: float


@dataclass(frozen=True)
class Profile:
    name: str
    backend: str
    model: str
    tiers: Mapping[str, str] = field(default_factory=dict, hash=False)
    """``large`` / ``medium`` / ``small`` -> a model, for the client's three aliases."""
    options: Mapping[str, Any] = field(default_factory=dict, hash=False)
    """Every other key of the profile's table, for the backend to read and check."""
    budget: Budget | None = None
    prices: Prices | None = None
    max_tokens: int = 4096
    models: tuple[str, ...] = ()
    """Further models a caller may name for this profile."""

    @property
    def known_models(self) -> tuple[str, ...]:
        seen: dict[str, None] = {self.model: None}
        seen.update({m: None for m in self.tiers.values()})
        seen.update({m: None for m in self.models})
        return tuple(seen)


@dataclass(frozen=True)
class Requirement:
    name: str
    satisfied: bool
    purpose: str
    fix: str = ""


# --- the ports -------------------------------------------------------------------------
@runtime_checkable
class Backend(Protocol):
    """One configured backend, opened for one profile."""

    key: str
    formats: frozenset[str]
    """Wire formats :meth:`send` accepts."""
    structured: bool
    """Whether :meth:`turn` can force a JSON Schema natively."""
    streaming: bool
    full_fidelity: bool
    """The models behind it accept everything the frontend format's own client sends."""
    losses: tuple[str, ...]
    """Features a caller loses through this backend, said in a sentence each."""

    def models(self) -> list[str]: ...

    def turn(self, turn: Turn) -> Iterator[Event]:
        """Stream one turn. Raises :class:`Unreachable` or :class:`UpstreamFailure`, at the
        latest when the first event is asked for."""
        ...

    def send(self, exchange: Exchange) -> Reply:
        """Forward an exchange. A ``count_tokens`` the backend cannot serve is a 404 reply."""
        ...

    def requirements(self) -> list[Requirement]: ...

    def healthy(self) -> bool: ...


@runtime_checkable
class BackendKind(Protocol):
    """What the entry point names: opens a :class:`Backend` for a profile."""

    key: str

    def open(self, profile: Profile, environ: Mapping[str, str]) -> Backend:
        """Raises ``opscore.errors.ConfigError`` naming what is missing."""
        ...


@dataclass(frozen=True)
class Translated:
    body: dict[str, Any]
    dropped: tuple[str, ...] = ()
    """What the target cannot carry and was left out: logged, never silent."""
    state: Any = None
    """Handed back to :meth:`Translator.stream` / :meth:`Translator.response`."""


@runtime_checkable
class Translator(Protocol):
    """A pair of wire formats, registered once."""

    source: str
    target: str

    def request(
        self, body: Mapping[str, Any], headers: Mapping[str, str], model: str
    ) -> Translated:
        """Raises ``ValueError`` for a request the target cannot carry at all (answered 400);
        what it can carry in part goes, and the rest is listed in ``dropped``."""
        ...

    def stream(self, events: Iterable[SseEvent], state: Any) -> Iterator[SseEvent]: ...

    def response(self, body: Mapping[str, Any], state: Any) -> dict[str, Any]: ...

    def error(self, status: int, body: bytes) -> dict[str, Any]:
        """An upstream failure in the source format's error shape, its reason kept."""
        ...
