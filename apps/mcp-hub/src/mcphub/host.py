"""Find the installed MCP servers and serve them together over Streamable HTTP.

Each server keeps its own session manager, mounted at ``/<name>``: its endpoint is
``/<name>/mcp``. Their lifespans run inside the host's, so one that cannot start does not
leave the others half started. A server whose builder fails is left out and said, not
fatal: the others are still worth serving.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Any

from opscore.errors import ValidationError
from starlette import routing
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mcphub.config import NAME, Mount

GROUP = "agent_plugins.mcp"
"""Entry point group: ``name = "package.module:function"``, the function builds the server."""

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
    points: Iterable[EntryPoint] | None = None,
    *,
    only: tuple[str, ...] = (),
    mounts: tuple[Mount, ...] = (),
) -> list[Served]:
    """Build each server. An unknown name in ``only`` is refused; a builder that fails is not.

    A server that a mount names is served only at its mounts, each built with the mount's
    options: one library per audience is one builder, mounted more than once."""
    found = list(installed() if points is None else points)
    mounted = {m.server for m in mounts}
    plan: list[tuple[str, EntryPoint | None, Mount | None]] = [
        (point.name, point, None) for point in found if point.name not in mounted
    ]
    for mount in mounts:
        point = next((p for p in found if p.name == mount.server), None)
        plan.append((mount.name, point, mount))
    names = [name for name, _, _ in plan]
    for name in only:
        if name not in names:
            raise ValidationError(
                f"no MCP server named {name!r} is installed or mounted",
                detail=f"served: {', '.join(names) or 'none'}",
            )
    served: list[Served] = []
    for name, point, given in plan:
        if only and name not in only:
            continue
        source = point.value if point else ""
        if given:
            source = f"{given.server}: {source}" if point else given.server
        if not NAME.match(name) or name in {s.name for s in served}:
            served.append(Served(name, source, None, "not a usable path name"))
            continue
        if point is None:
            problem = f"no MCP server named {given.server!r} is installed" if given else ""
            served.append(Served(name, source, None, problem))
            continue
        try:
            make: Callable[..., Any] = point.load()
            served.append(Served(name, source, make(**(given.options if given else {}))))
        except Exception as exc:  # noqa: BLE001 - one product must not take the others down
            # a refusal's detail is what fixes it (the mount to add): say it with the problem
            detail = getattr(exc, "detail", "")
            problem = f"{type(exc).__name__}: {exc}" + (f" ({detail})" if detail else "")
            served.append(Served(name, source, None, problem))
            logger.error("MCP server %r left out: %s", name, exc)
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
    routes += [routing.Mount(f"/{name}", app=inner) for name, inner in apps.items()]
    return Starlette(routes=routes, lifespan=lifespan)
