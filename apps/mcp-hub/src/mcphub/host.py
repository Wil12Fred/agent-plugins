"""Find the installed MCP servers and serve them together over Streamable HTTP.

Each server keeps its own session manager, mounted at ``/<name>``: its endpoint is
``/<name>/mcp``. Their lifespans run inside the host's, so one that cannot start does not
leave the others half started. A server whose builder fails is left out and said, not
fatal: the others are still worth serving.
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Any

from opscore.errors import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

GROUP = "agent_plugins.mcp"
"""Entry point group: ``name = "package.module:function"``, the function builds the server."""
NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")

logger = logging.getLogger("mcphub")


@dataclass(frozen=True)
class Served:
    name: str
    source: str
    server: Any | None
    problem: str = ""

    @property
    def path(self) -> str:
        return f"/{self.name}/mcp"

    def row(self) -> dict[str, str]:
        state = "serving" if self.server is not None else "left out"
        return {
            "name": self.name,
            "path": self.path,
            "state": state,
            "source": self.source,
            "problem": self.problem,
        }


def installed() -> list[EntryPoint]:
    return sorted(entry_points(group=GROUP), key=lambda point: point.name)


def build(
    points: Iterable[EntryPoint] | None = None, *, only: tuple[str, ...] = ()
) -> list[Served]:
    """Build each server. An unknown name in ``only`` is refused; a builder that fails is not."""
    found = list(installed() if points is None else points)
    names = [point.name for point in found]
    for name in only:
        if name not in names:
            raise ValidationError(
                f"no MCP server named {name!r} is installed",
                detail=f"installed: {', '.join(names) or 'none'}",
            )
    served: list[Served] = []
    for point in found:
        if only and point.name not in only:
            continue
        if not NAME.match(point.name) or point.name in {s.name for s in served}:
            served.append(Served(point.name, point.value, None, "not a usable path name"))
            continue
        try:
            make: Callable[[], Any] = point.load()
            served.append(Served(point.name, point.value, make()))
        except Exception as exc:  # noqa: BLE001 - one product must not take the others down
            served.append(Served(point.name, point.value, None, f"{type(exc).__name__}: {exc}"))
            logger.error("MCP server %r left out: %s", point.name, exc)
    return served


def app(served: list[Served], *, host: str = "127.0.0.1") -> Starlette:
    """One ASGI app: each server at ``/<name>/mcp``, and ``/`` listing them."""
    apps = {s.name: s.server.streamable_http_app(host=host) for s in served if s.server}

    async def index(_request: Request) -> JSONResponse:
        return JSONResponse({"servers": [s.row() for s in served]})

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async with contextlib.AsyncExitStack() as stack:
            for inner in apps.values():
                await stack.enter_async_context(inner.router.lifespan_context(inner))
            yield

    routes: list[Any] = [Route("/", index)]
    routes += [Mount(f"/{name}", app=inner) for name, inner in apps.items()]
    return Starlette(routes=routes, lifespan=lifespan)
