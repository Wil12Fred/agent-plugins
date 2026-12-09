"""Operations by name, raw paths kept under /api/v4, GitLab's two kinds of pages,
and the write gate. Every refusal has an allowed case beside it."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from conftest import HOST, TOKEN, FakeGitLab, Handler, json_answer
from opscore.errors import ApiError, AuthenticationError, GuardError, ValidationError
from opscore.output import Output, set_output
from opscore.rest import Call, Request, Response

from gitlabctl import cli, endpoints

Install = Callable[[Handler], FakeGitLab]
REAL_CATALOG = endpoints.catalog  # before the fixture swaps in the tiny document


def test_rule_an_unknown_first_word_is_an_operation_and_ours_always_win() -> None:
    """`gitlabctl repos` stays ours; `gitlabctl get-api-v4-user` is the API's."""
    assert cli.route(["get-api-v4-user"]) == ["api", "call", "get-api-v4-user"]
    assert cli.route(["--json", "get-api-v4-user"]) == ["--json", "api", "call", "get-api-v4-user"]
    for ours in (["repos", "--group", "g"], ["reviews"], ["api", "list"], ["mcp"]):
        assert cli.route(ours) == ours
    assert cli.route(["--help"]) == ["--help"]
    assert cli.route([]) == []


def test_rule_the_method_alone_decides_a_read() -> None:
    """REST: GET and HEAD read, every other method writes. Control: each side has members."""
    assert all(endpoints.reads(m) for m in ("GET", "get", "HEAD"))
    assert not any(endpoints.reads(m) for m in ("POST", "PUT", "PATCH", "DELETE"))


@pytest.mark.parametrize(
    "path",
    [
        "user",  # not absolute
        "//evil.example.com/x",  # protocol-relative: another host
        "/https://evil.example.com/x",
        "/projects/../users",
        "/projects/%2e%2e/users",  # the same, encoded
        "/projects/%252e%252e/users",  # and encoded twice
        "/projects/1?private_token=x",  # a query belongs in --name value
        "/projects/1#x",
        "/projects 1",
        "/projects\\..\\users",
        "/projects/1/\x00",
    ],
)
def test_rule_a_raw_path_stays_under_the_api(path: str) -> None:
    """A path is joined to GITLAB_HOST, so it may not name a host or climb out of /api/v4."""
    with pytest.raises(ValidationError):
        endpoints.api_path(path)


def test_control_ordinary_paths_pass_and_land_under_api_v4() -> None:
    assert endpoints.api_path("/user") == "/api/v4/user"
    assert endpoints.api_path("/projects/group%2Fproject/merge_requests") == (
        "/api/v4/projects/group%2Fproject/merge_requests"
    )
    assert endpoints.api_path("/api/v4/user") == "/api/v4/user"  # the prefix is not doubled
    assert endpoints.api_path("/projects/1/repository/files/a.b.c%2Fd..e") == (
        "/api/v4/projects/1/repository/files/a.b.c%2Fd..e"
    )


def test_rule_version_is_a_parameter_here_not_a_reserved_flag() -> None:
    """The shared parser keeps `--version` for products with several documents. GitLab has one,
    and some operations take a `version` query parameter: it must reach them, not vanish."""
    args = endpoints.arguments(["--id", "1", "--version", "2", "--dry-run"])
    assert args.params == {"id": ["1"], "version": ["2"]}
    assert args.flags == {"dry-run": "true"}


BASE = Call("GET", "/api/v4/projects", "list projects", params={"per_page": "2"})


def test_rule_x_next_page_names_the_next_page_and_is_empty_on_the_last() -> None:
    nxt = endpoints.next_call(BASE, Response(200, b"[]", {"x-next-page": "3"}), HOST)
    assert nxt is not None and nxt.params == {"per_page": "2", "page": "3"}
    assert endpoints.next_call(BASE, Response(200, b"[]", {"x-next-page": ""}), HOST) is None
    assert endpoints.next_call(BASE, Response(200, b"[]"), HOST) is None
    with pytest.raises(ApiError):
        endpoints.next_call(BASE, Response(200, b"[]", {"x-next-page": "../x"}), HOST)


def test_rule_a_keyset_link_is_followed_only_on_the_same_host_and_path() -> None:
    """A Link header is a whole URL: following one elsewhere would send the token there."""
    link = f'<{HOST}/api/v4/projects?id_after=9&pagination=keyset&per_page=2>; rel="next"'
    nxt = endpoints.next_call(BASE, Response(200, b"[]", {"link": link}), HOST)
    assert nxt is not None
    assert nxt.params == {"id_after": "9", "pagination": "keyset", "per_page": "2"}
    for elsewhere in (
        '<https://evil.example.com/api/v4/projects?page=2>; rel="next"',
        f'<{HOST}/api/v4/users?page=2>; rel="next"',
        '<http://gitlab.example.com/api/v4/projects?page=2>; rel="next"',
    ):
        with pytest.raises(ApiError):
            endpoints.next_call(BASE, Response(200, b"[]", {"link": elsewhere}), HOST)
    first = f'<{HOST}/api/v4/projects?page=1>; rel="first"'
    assert endpoints.next_call(BASE, Response(200, b"[]", {"link": first}), HOST) is None


def test_rule_paginate_joins_every_page_and_asks_for_a_hundred_at_a_time(fake: Install) -> None:
    def pages(request: Request) -> Response:
        page = int(str(request.params.get("page", "1")))
        return json_answer(
            [page * 10, page * 10 + 1], x_next_page="" if page == 3 else str(page + 1)
        )

    gitlab = fake(pages)
    got = endpoints.send(Call("GET", "/api/v4/projects", "list"), paginate=True)
    assert got == [10, 11, 20, 21, 30, 31]
    assert [r.params.get("page") for r in gitlab.seen] == [None, "2", "3"]
    assert all(r.params["per_page"] == "100" for r in gitlab.seen)


def test_control_without_paginate_one_page_is_one_request(fake: Install) -> None:
    gitlab = fake(lambda r: json_answer([1], x_next_page="2"))
    assert endpoints.send(Call("GET", "/api/v4/projects", "list")) == [1]
    assert len(gitlab.seen) == 1 and "per_page" not in gitlab.seen[0].params


def test_rule_paging_stops_at_the_cap_and_says_so(fake: Install) -> None:
    warned: list[str] = []
    fake(lambda r: json_answer([1], x_next_page=str(int(str(r.params.get("page", "1"))) + 1)))
    client = endpoints.rest()
    got = endpoints.every_page(client, Call("GET", "/api/v4/x", "x"), limit=3, warn=warned.append)
    assert got == [1, 1, 1] and "stopped after 3 pages" in warned[0]


def test_rule_a_write_is_refused_unconfirmed_before_anything_is_sent(fake: Install) -> None:
    gitlab = fake(lambda r: json_answer({"id": 1}, 201))
    write = Call("POST", "/api/v4/projects/1/merge_requests/2/notes", "note", body={"body": "x"})
    with pytest.raises(GuardError):
        endpoints.execute(write)
    assert gitlab.seen == []
    rehearsal = endpoints.execute(write, dry_run=True)
    assert rehearsal == {"dry_run": True, "request": write.view()}
    assert gitlab.seen == []
    with pytest.raises(ValidationError):
        endpoints.execute(write, paginate=True, confirmed=True)
    assert gitlab.seen == []
    assert endpoints.execute(write, confirmed=True) == {"id": 1}  # control: confirmed, it goes
    assert len(gitlab.seen) == 1 and json.loads(gitlab.seen[0].content or b"") == {"body": "x"}


def test_rule_a_write_is_never_repeated_but_a_read_is(fake: Install) -> None:
    """A write that got a 503 may have happened; only a GET is sent again."""
    gitlab = fake(lambda r: Response(503, b"busy"))
    with pytest.raises(ApiError):
        endpoints.execute(Call("DELETE", "/api/v4/projects/1", "delete"), confirmed=True)
    assert len(gitlab.seen) == 1
    gitlab.seen.clear()
    with pytest.raises(ApiError):
        endpoints.execute(Call("GET", "/api/v4/projects/1", "read"))
    assert len(gitlab.seen) > 1


def test_rule_the_token_is_a_header_and_never_in_an_error(fake: Install) -> None:
    gitlab = fake(lambda r: Response(401, f'{{"message":"bad token {TOKEN}"}}'.encode()))
    with pytest.raises(AuthenticationError) as caught:
        endpoints.send(Call("GET", "/api/v4/user", "read me"))
    assert gitlab.seen[0].headers["PRIVATE-TOKEN"] == TOKEN
    assert gitlab.seen[0].url == f"{HOST}/api/v4/user"
    assert TOKEN not in json.dumps(caught.value.as_dict())


def test_rule_text_is_text_binary_is_refused_head_is_its_headers() -> None:
    raw = Response(200, f"log line {TOKEN}\n".encode(), {"content-type": "text/plain"})
    assert endpoints.decode(raw, "GET", (TOKEN,)) == "log line <redacted>\n"
    with pytest.raises(ApiError):
        gzip = Response(200, b"\x1f\x8b", {"content-type": "application/gzip"})
        endpoints.decode(gzip, "GET", ())
    head = Response(200, b"", {"x-gitlab-size": "3", "set-cookie": "s=1"})
    assert endpoints.decode(head, "HEAD", ()) == {"status": 200, "headers": {"x-gitlab-size": "3"}}
    assert endpoints.decode(json_answer({"a": 1}), "GET", ()) == {"a": 1}  # control


def test_rule_an_operation_fills_its_path_encoded_and_runs(
    fake: Install, capsys: pytest.CaptureFixture[str]
) -> None:
    """`get-api-v4-projects-id-merge-requests --id group/project`: the project's path is one
    encoded segment, as GitLab expects."""
    gitlab = fake(lambda r: json_answer([{"iid": 1}]))
    set_output(Output(json_mode=True))
    endpoints.run_operation(
        "get-api-v4-projects-id-merge-requests", ["--id", "group/project", "--state", "opened"]
    )
    assert gitlab.seen[0].url == f"{HOST}/api/v4/projects/group%2Fproject/merge_requests"
    assert gitlab.seen[0].params == {"state": "opened"}
    assert json.loads(capsys.readouterr().out)["data"] == [{"iid": 1}]
    # GitLab's docs write the path encoded; it must not be encoded twice (a false 404).
    args = ["--id", "group%2Fproject"]
    endpoints.run_operation("get-api-v4-projects-id-merge-requests", args)
    assert gitlab.seen[1].url == gitlab.seen[0].url
    endpoints.run_operation("get-api-v4-projects-id-merge-requests", ["--id", "../../user"])
    assert gitlab.seen[2].url == f"{HOST}/api/v4/projects/..%2F..%2Fuser/merge_requests"
    with pytest.raises(ValidationError):
        endpoints.run_operation("get-api-v4-projects-id-merge-requests", ["--id", "%2E%2E"])
    with pytest.raises(ValidationError):  # control: an unknown parameter is named, not dropped
        endpoints.run_operation(
            "get-api-v4-projects-id-merge-requests", ["--id", "1", "--nope", "x"]
        )


def test_rule_a_raw_request_writes_only_when_confirmed(
    fake: Install, capsys: pytest.CaptureFixture[str]
) -> None:
    gitlab = fake(lambda r: json_answer({"ok": True}))
    set_output(Output(json_mode=True))
    with pytest.raises(GuardError):
        endpoints.run_request("POST", "/projects/1/star", [])
    endpoints.run_request("POST", "/projects/1/star", ["--dry-run"])
    assert gitlab.seen == []
    shown: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert shown["data"]["request"] == {"method": "POST", "path": "/api/v4/projects/1/star"}
    endpoints.run_request("POST", "/projects/1/star", ["--confirm-prod-write"])
    assert [r.method for r in gitlab.seen] == ["POST"]


def test_the_spec_is_converted_from_yaml_once_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    """GitLab publishes YAML; the shared cache holds JSON. A second load does not download."""
    import httpx
    import yaml  # type: ignore[import-untyped]  # pyyaml ships no annotations

    monkeypatch.setattr(endpoints, "catalog", REAL_CATALOG)
    downloads: list[str] = []
    document = {"openapi": "3.0.0", "info": {"version": "1.2"}, "paths": {"/api/v4/x": {"get": {}}}}

    class Answer:
        content = yaml.safe_dump(document).encode()

        def raise_for_status(self) -> None:
            return None

    def get(url: str, **_: Any) -> Answer:
        downloads.append(url)
        return Answer()

    monkeypatch.setattr(httpx, "get", get)
    found = endpoints.catalog()
    assert [op.path for op in found.items] == ["/api/v4/x"]
    assert endpoints.catalog().items == found.items
    assert downloads == [endpoints.SPEC_URL]
    assert endpoints.spec_version() == "1.2"
