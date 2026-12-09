"""The gateway turns an API description into commands, and refuses what it cannot send."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from opscore import apigateway as gw
from opscore.errors import NotFoundError, ValidationError
from opscore.rest import Call

DOC: dict[str, Any] = {
    "openapi": "3.0.1",
    "components": {
        "parameters": {
            "Id": {
                "name": "messageId",
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            }
        },
        "schemas": {
            "Message": {
                "type": "object",
                "required": ["text"],
                "properties": {"text": {"type": "string"}, "tags": {"type": "array"}},
            }
        },
    },
    "paths": {
        "/v1/message": {
            "post": {
                "operationId": "postMessage",
                "summary": "Send a message",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {"schema": {"$ref": "#/components/schemas/Message"}}
                    },
                },
            },
            "get": {
                "operationId": "listMessages",
                "parameters": [
                    {"name": "id", "in": "query", "schema": {"type": "array", "items": {}}},
                    {"name": "limit", "in": "query", "schema": {"type": "integer"}},
                ],
            },
        },
        "/v1/message/{messageId}": {
            "parameters": [{"$ref": "#/components/parameters/Id"}],
            "put": {
                "operationId": "putMessage",
                "requestBody": {"content": {"application/json": {"schema": {}}}},
            },
            "delete": {"operationId": "deleteMessage"},
        },
        "/v1/search": {"post": {"operationId": "searchMessages"}},
        "/v1/upload": {
            "post": {
                "operationId": "uploadFile",
                "requestBody": {"content": {"multipart/form-data": {"schema": {}}}},
            }
        },
    },
}


def catalog() -> gw.Catalog:
    return gw.Catalog.of("Example API", DOC)


def test_rule_operations_are_named_by_their_id_in_kebab_case_and_found_either_way() -> None:
    """The user's spelling is the API's: `put-message` and `putMessage` are one operation."""
    found = catalog()
    assert found.get("put-message") is found.get("putMessage")
    assert found.get("put-message").path == "/v1/message/{messageId}"
    assert gw.kebab("chat.postMessage") == "chat-post-message"
    assert gw.kebab("getHTTPStatus") == "get-http-status"


def test_rule_an_unknown_operation_names_the_closest_ones() -> None:
    with pytest.raises(NotFoundError) as caught:
        catalog().get("message")
    assert "post-message" in str(caught.value.detail)
    with pytest.raises(NotFoundError) as typo:
        catalog().get("put-mesage")
    assert "put-message" in str(typo.value.detail)


def test_rule_a_shared_path_parameter_by_reference_reaches_every_method() -> None:
    op = catalog().get("delete-message")
    assert [(p.name, p.location, p.required) for p in op.params] == [("messageId", "path", True)]


def test_rule_the_path_is_filled_and_escaped_and_the_query_repeats_a_list() -> None:
    """`--messageId a/b` must not become a second path segment."""
    put = gw.call(
        catalog().get("put-message"),
        gw.parse(["--messageId", "a/b"]),
        {"text": "x"},
    )
    assert put == Call("PUT", "/v1/message/a%2Fb", "put-message", body={"text": "x"})
    listed = gw.call(
        catalog().get("list-messages"), gw.parse(["--id", "1", "--id=2", "--limit", "5"])
    )
    assert listed.params == {"id": ["1", "2"], "limit": "5"}


def test_rule_missing_and_unknown_parameters_are_refused_before_anything_is_sent() -> None:
    op = catalog().get("put-message")
    with pytest.raises(ValidationError, match="needs --messageId"):
        gw.call(op, gw.parse([]))
    with pytest.raises(ValidationError, match="no parameter --channel"):
        gw.call(op, gw.parse(["--messageId", "1", "--channel", "C1"]))


def test_rule_a_required_body_is_asked_for_and_a_bodiless_operation_refuses_one() -> None:
    with pytest.raises(ValidationError, match="needs a body"):
        gw.call(catalog().get("post-message"), gw.parse([]))
    with pytest.raises(ValidationError, match="takes no body"):
        gw.call(catalog().get("delete-message"), gw.parse(["--messageId", "1"]), {"a": 1})


def test_rule_a_non_json_body_is_refused_rather_than_sent_wrong() -> None:
    """Multipart cannot be faked with a JSON object; say so and point elsewhere."""
    with pytest.raises(ValidationError, match="not JSON"):
        gw.call(catalog().get("upload-file"), gw.parse([]), {"file": "x"})


def test_rule_fields_build_a_nested_body_and_typed_fields_are_typed(tmp_path: Path) -> None:
    note = tmp_path / "note.txt"
    note.write_text("from a file")
    args = gw.parse(
        [
            "-f", "text=12",
            "-F", "count=12",
            "-F", "ok=true",
            "-f", "meta[owner][name]=x",
            "-f", "tags[]=a",
            "-f", "tags[]=b",
            "-F", "doc=@" + str(note),
            "-F", 'raw={"k": [1]}',
        ]
    )  # fmt: skip
    built = gw.body(args, read=lambda p: Path(p).read_text())
    assert built == {
        "text": "12",
        "count": 12,
        "ok": True,
        "meta": {"owner": {"name": "x"}},
        "tags": ["a", "b"],
        "doc": "from a file",
        "raw": {"k": [1]},
    }


def test_rule_input_and_fields_are_exclusive_and_input_must_be_json() -> None:
    with pytest.raises(ValidationError, match="not both"):
        gw.body(gw.parse(["--input", "x", "-f", "a=1"]), read=lambda _: "{}")
    with pytest.raises(ValidationError, match="not JSON"):
        gw.body(gw.parse(["--input", "x"]), read=lambda _: "nope")
    assert gw.body(gw.parse(["--input", "x"]), read=lambda _: '{"a": 1}') == {"a": 1}


def test_rule_reserved_options_are_not_api_parameters() -> None:
    args = gw.parse(["--dry-run", "--version", "2", "--limit", "5"])
    assert args.flags == {"dry-run": "true", "version": "2"}
    assert args.params == {"limit": ["5"]}


def test_rule_a_read_is_a_get_or_an_operation_named_for_reading() -> None:
    """A search with a body is a POST and still reads; a delete never does."""
    found = catalog()
    assert found.get("search-messages").reads
    assert found.get("list-messages").reads
    assert not found.get("post-message").reads
    assert not found.get("delete-message").reads


def test_rule_raw_requests_need_a_known_method_and_an_absolute_path() -> None:
    made = gw.raw_call("post", "/v1/message", gw.parse([]), {"text": "x"})
    assert (made.method, made.path) == ("POST", "/v1/message")
    with pytest.raises(ValidationError):
        gw.raw_call("FETCH", "/v1", gw.parse([]))
    with pytest.raises(ValidationError):
        gw.raw_call("GET", "v1", gw.parse([]))


def test_rule_pages_are_joined_under_the_first_answer_s_list() -> None:
    answers = [{"values": [1, 2], "next": "b"}, {"values": [3], "next": ""}]
    sent: list[Call] = []

    def perform(c: Call) -> Any:
        sent.append(c)
        return answers[len(sent) - 1]

    def pager(c: Call, answer: Any) -> Call | None:
        return gw.with_params(c, cursor=answer["next"]) if answer["next"] else None

    merged = gw.pages(Call("GET", "/v1/x", "list"), perform, pager)
    assert merged["values"] == [1, 2, 3] and merged["pages"] == 2
    assert sent[1].params == {"cursor": "b"}


def test_rule_the_description_is_cached_and_a_stale_one_still_serves_offline(
    tmp_path: Path,
) -> None:
    source = gw.Source("example", "https://example.invalid/doc.json", "Example API")
    fetched: list[str] = []

    def fetch(url: str) -> bytes:
        fetched.append(url)
        return json.dumps(DOC).encode()

    assert gw.load(source, tmp_path, fetch=fetch).get("post-message")
    gw.load(source, tmp_path, fetch=fetch)
    assert len(fetched) == 1  # fresh: not downloaded again

    def offline(url: str) -> bytes:
        raise OSError("no network")

    assert gw.load(source, tmp_path, refresh=True, fetch=offline).get("post-message")
    with pytest.raises(ValidationError, match="could not download"):
        gw.load(source, tmp_path / "empty", fetch=offline)


def test_rule_swagger_two_body_parameters_are_read_too() -> None:
    doc = {
        "swagger": "2.0",
        "paths": {
            "/a.b": {
                "post": {
                    "operationId": "a.b",
                    "parameters": [
                        {"name": "channel", "in": "query", "type": "string", "required": True},
                        {"name": "token", "in": "header", "type": "string"},
                    ],
                }
            }
        },
    }
    op = gw.Catalog.of("old", doc).get("a.b")
    assert op.name == "a-b"
    assert [p.name for p in op.params] == ["channel", "token"]


def test_rule_a_dot_segment_is_refused_because_the_client_would_climb_the_path() -> None:
    """`--messageId ..` on a delete would reach the parent resource and delete that."""
    op = catalog().get("delete-message")
    for bad in ("..", ".", ""):
        with pytest.raises(ValidationError, match="cannot be"):
            gw.call(op, gw.parse(["--messageId", bad]))
    assert gw.call(op, gw.parse(["--messageId", "..x"])).path == "/v1/message/..x"  # control


def test_rule_a_path_value_already_encoded_is_sent_as_written_not_encoded_twice() -> None:
    """`--id group%2Frepo` (the form GitLab's docs give) went out as `group%252Frepo` and
    answered a false 404. Control: the plain `group/repo` reaches the same path."""
    op = catalog().get("delete-message")
    for given in ("a%2Fb", "a/b", "a%2fb"):
        assert gw.call(op, gw.parse(["--messageId", given])).path == "/v1/message/a%2Fb", given
    assert gw.call(op, gw.parse(["--messageId", "100%"])).path == "/v1/message/100%25"


def test_rule_an_encoded_dot_segment_is_refused_and_a_climb_stays_one_segment() -> None:
    """Decoding first must not let `%2E%2E` through as a real `..`. Control: `../../user` is
    one encoded segment, never two steps up."""
    op = catalog().get("delete-message")
    for bad in ("%2E%2E", "%2e", "%2E."):
        with pytest.raises(ValidationError, match="cannot be"):
            gw.call(op, gw.parse(["--messageId", bad]))
    climb = gw.call(op, gw.parse(["--messageId", "../../user"]))
    assert climb.path == "/v1/message/..%2F..%2Fuser"


def test_rule_an_escape_that_is_not_utf8_is_refused_not_replaced() -> None:
    """`a%FFb` decoded leniently became `a\ufffdb` and named another resource. Controls: a
    valid escape and a literal `%` that escapes nothing still go through."""
    op = catalog().get("delete-message")
    with pytest.raises(ValidationError, match="--messageId"):
        gw.call(op, gw.parse(["--messageId", "a%FFb"]))
    assert gw.call(op, gw.parse(["--messageId", "caf%C3%A9"])).path == "/v1/message/caf%C3%A9"
    assert gw.call(op, gw.parse(["--messageId", "50%off"])).path == "/v1/message/50%25off"


def test_rule_a_switch_given_a_value_is_refused_rather_than_read_as_yes() -> None:
    """`--confirm-prod-write=false` once confirmed the write."""
    for token in ("--confirm-prod-write=false", "--dry-run=no", "--paginate=0"):
        with pytest.raises(ValidationError, match="takes no value"):
            gw.parse([token])
    assert gw.parse(["--confirm-prod-write"]).flags == {"confirm-prod-write": "true"}


def test_rule_fields_may_be_joined_with_an_equals_sign() -> None:
    """`--field=a=1` was once dropped silently, and the write went out without it."""
    args = gw.parse(["--field=a=1", "--raw-field=b=2", "-f", "c=3"])
    assert args.fields == [("a", "1", True), ("b", "2", False), ("c", "3", False)]
    assert args.flags == {}


def test_rule_a_torn_cache_is_downloaded_again_not_trusted(tmp_path: Path) -> None:
    source = gw.Source("example", "https://example.invalid/doc.json", "Example API")
    (tmp_path / "example.json").write_text('{"paths": {')  # a writer died mid-file
    assert gw.load(source, tmp_path, fetch=lambda _: json.dumps(DOC).encode()).get("post-message")
    assert not list(tmp_path.glob("*.part"))


def test_rule_a_post_read_pages_through_its_body_and_a_stuck_pager_stops() -> None:
    """A POST search takes its offset in the body; in the query it repeated page one 100 times."""
    first = Call("POST", "/v1/search", "search", body={"q": "x"})
    moved = gw.with_body(first, startAt=2, nextPageToken="12345")
    assert moved.body == {"q": "x", "startAt": 2, "nextPageToken": "12345"}
    assert gw.with_params(first, startAt="2").params == {"startAt": "2"}  # a POST paged by query

    sent: list[Call] = []

    def perform(c: Call) -> Any:
        sent.append(c)
        return {"values": [1]}

    merged = gw.pages(first, perform, lambda c, _: c)  # a pager that never advances
    assert merged["pages"] == 1 and len(sent) == 1


def test_rule_message_lists_are_not_the_results() -> None:
    assert gw.items_key({"issues": [1], "warningMessages": ["w"]}) == "issues"


def test_rule_where_an_operation_pages_is_read_from_its_description() -> None:
    """Some POSTs page through the query: their body has no paging field."""
    in_body = gw.Operation(
        "s",
        "s",
        "POST",
        "/s",
        body=("application/json",),
        body_fields=(("startAt", "integer", False),),
    )
    in_query = gw.Operation(
        "l",
        "l",
        "POST",
        "/l",
        body=("application/json",),
        params=(gw.Param("startAt", "query"),),
        body_fields=(("ids", "array", False),),
    )
    assert gw.pages_in_body(in_body, "startAt", "nextPageToken")
    assert not gw.pages_in_body(in_query, "startAt", "nextPageToken")


def test_rule_a_credential_header_parameter_is_refused_so_the_configured_one_is_sent() -> None:
    """Some operations declare an `Authorization` header parameter; passed, it would replace
    the product's own credential in the request. Control: another header passes through."""
    op = gw.Operation(
        "get-board",
        "getBoard",
        "GET",
        "/board",
        params=(
            gw.Param("Authorization", "header"),
            gw.Param("cookie", "header"),
            gw.Param("X-Trace", "header"),
        ),
    )
    for name in ("Authorization", "cookie"):
        with pytest.raises(ValidationError, match="cannot be passed"):
            gw.call(op, gw.parse([f"--{name}", "Bearer other"]))
    assert gw.call(op, gw.parse(["--X-Trace", "1"])).headers == {"X-Trace": "1"}


def test_rule_a_required_credential_header_is_not_asked_for_and_still_refused() -> None:
    """Some operations declare `Authorization` as a *required* header: they said "needs
    --Authorization" when it was left out and "cannot be passed" when given, so none could run.
    Left out, the call is built with the configured credential to come; given, the refusal says
    why. Control: a required header that is not a credential is still asked for."""
    op = gw.Operation(
        "get-repository",
        "getRepository",
        "GET",
        "/repository",
        params=(gw.Param("Authorization", "header", required=True),),
    )
    assert gw.call(op, gw.parse([])).headers == {}
    with pytest.raises(ValidationError, match="cannot be passed") as refused:
        gw.call(op, gw.parse(["--Authorization", "Bearer other"]))
    assert "credential of its own" in str(refused.value.detail)
    assert "never takes a credential from a caller" in str(refused.value.detail)
    traced = gw.Operation(
        "get-trace", "getTrace", "GET", "/t", params=(gw.Param("X-Trace", "header", True),)
    )
    with pytest.raises(ValidationError, match="needs --X-Trace"):
        gw.call(traced, gw.parse([]))
