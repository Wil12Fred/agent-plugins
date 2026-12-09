"""A fake GitLab: a tiny published document, and a transport that answers from a table.

Nothing here reaches a network. The host is example.com and the token is a made-up value.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from opscore import apigateway as gw
from opscore.rest import Request, Response, Rest

from gitlabctl import endpoints

HOST = "https://gitlab.example.com"
TOKEN = "glpat-test-token-0123456789"  # namegate: allow

DOC: dict[str, Any] = {
    "openapi": "3.0.0",
    "info": {"version": "0.0"},
    "paths": {
        "/api/v4/user": {"get": {"operationId": "getApiV4User", "summary": "The current user"}},
        "/api/v4/projects/{id}/merge_requests": {
            "get": {
                "operationId": "getApiV4ProjectsIdMergeRequests",
                "summary": "List merge requests",
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "state", "in": "query", "schema": {"type": "string"}},
                    {"name": "version", "in": "query", "schema": {"type": "string"}},
                ],
            },
        },
        "/api/v4/projects/{id}/merge_requests/{merge_request_iid}/notes": {
            "post": {
                "operationId": "postApiV4ProjectsIdMergeRequestsMergeRequestIidNotes",
                "summary": "Create a note",
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {
                        "name": "merge_request_iid",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer"},
                    },
                ],
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {"body": {"type": "string"}},
                                "required": ["body"],
                            }
                        }
                    }
                },
            }
        },
        "/api/v4/projects/{id}/repository/branches/{branch}": {
            "head": {"operationId": "headApiV4ProjectsIdRepositoryBranchesBranch"},
        },
    },
}

Handler = Callable[[Request], Response]


class FakeGitLab:
    """Answers each request with ``handler`` and remembers it."""

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.seen: list[Request] = []

    def __call__(self, request: Request) -> Response:
        self.seen.append(request)
        return self.handler(request)

    def client(self) -> Rest:
        return Rest(
            HOST,
            headers={"PRIVATE-TOKEN": TOKEN},
            secrets=(TOKEN,),
            transport=self,
            sleep=lambda _: None,
        )


def json_answer(body: Any, status: int = 200, **headers: str) -> Response:
    return Response(
        status,
        json.dumps(body).encode(),
        {
            "content-type": "application/json",
            **{k.replace("_", "-"): v for k, v in headers.items()},
        },
    )


@pytest.fixture(autouse=True)
def configured(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> Iterator[None]:
    """Every offline test runs against example.com, with the tiny document and no project
    file. An integration test keeps the real environment it was configured with."""
    if request.node.get_closest_marker("integration"):
        yield
        return
    monkeypatch.setenv("GITLAB_HOST", HOST)
    monkeypatch.setenv("GITLAB_TOKEN", TOKEN)
    monkeypatch.delenv("GITLAB_KEYRING_SERVICE", raising=False)
    monkeypatch.delenv("GITLAB_KEYRING_ACCOUNT", raising=False)
    monkeypatch.setenv("GITLABCTL_CONFIG", "")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(endpoints, "catalog", lambda **_: gw.Catalog.of("test", DOC))
    yield


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], FakeGitLab]:
    """Install a fake GitLab as the client every call uses."""

    def install(handler: Handler) -> FakeGitLab:
        found = FakeGitLab(handler)
        monkeypatch.setattr(endpoints, "rest", lambda settings=None: found.client())
        return found

    return install
