"""The draft-07 subset: what is refused, what validates, what a partial answer reads as."""

from __future__ import annotations

from typing import Any

import pytest

from opscore import jsonschema as schema

PERSON: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 1},
        "age": {"type": "integer", "minimum": 0},
        "tags": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
        "level": {"enum": ["a1", "a2", "b1"]},
    },
    "required": ["name", "age"],
    "additionalProperties": False,
}


def test_a_usable_schema_has_no_problems() -> None:
    """Control: an ordinary object schema passes the check."""
    assert schema.check(PERSON) == []


@pytest.mark.parametrize(
    ("bad", "said"),
    [
        ({"type": "array"}, '"type": "object"'),
        ({"type": "object", "properties": {"a": {"$ref": "http://x.example/s"}}}, "local"),
        ({"type": "object", "requried": ["a"]}, "unsupported keyword"),
        ({"type": "object", "properties": {"a": {"type": "text"}}}, "expected one of"),
        ({"type": "object", "properties": {"a": {"pattern": "("}}}, "regular expression"),
        ({"type": "object", "properties": {"a": {"$ref": "#/definitions/none"}}}, "nothing"),
        ([], "must be an object"),
    ],
)
def test_an_unusable_schema_is_refused(bad: Any, said: str) -> None:
    """Rule: what is not implemented is refused (invalid_schema), never ignored."""
    problems = schema.check(bad)
    assert problems and any(said in p for p in problems), problems


def test_a_matching_answer_validates() -> None:
    """Control: a valid object has no errors."""
    assert schema.validate({"name": "x", "age": 3, "tags": ["a", "b"]}, PERSON) == []


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ({"age": 3}, "$.name: required"),
        ({"name": "x", "age": -1}, "minimum"),
        ({"name": "x", "age": 1.5}, "expected integer"),
        ({"name": "x", "age": True}, "expected integer"),
        ({"name": "x", "age": 1, "extra": 1}, "not an allowed property"),
        ({"name": "x", "age": 1, "tags": ["a", "a"]}, "repeats"),
        ({"name": "x", "age": 1, "level": "c2"}, "one of"),
        ({"name": "", "age": 1}, "shorter"),
    ],
)
def test_a_wrong_answer_says_where(answer: Any, said: str) -> None:
    """Rule: each failure names its path, so the retry prompt can say what to fix."""
    errors = schema.validate(answer, PERSON)
    assert any(said in e for e in errors), errors


def test_combinators_and_refs() -> None:
    """Rule: anyOf/oneOf/not and local $ref are applied."""
    tree = {
        "type": "object",
        "definitions": {"n": {"type": "integer"}},
        "properties": {
            "a": {"$ref": "#/definitions/n"},
            "b": {"oneOf": [{"type": "integer"}, {"type": "number"}]},
            "c": {"not": {"type": "null"}},
        },
    }
    assert schema.check(tree) == []
    assert schema.validate({"a": 1, "b": 1.5, "c": 1}, tree) == []
    errors = schema.validate({"a": "x", "b": 2, "c": None}, tree)
    assert len(errors) == 3, errors


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ("  [1]  ", [1]),
    ],
)
def test_an_answer_is_read_as_json(text: str, value: Any) -> None:
    """Rule: a fenced answer is unwrapped; the fence is not part of it."""
    assert schema.parse_answer(text) == (value, "")


def test_text_that_is_not_json_says_so() -> None:
    """Control: prose is not an answer."""
    value, why = schema.parse_answer("Sure! Here it is.")
    assert value is None and "not JSON" in why


@pytest.mark.parametrize(
    ("prefix", "partial"),
    [
        ('{"name": "Ad', {"name": "Ad"}),
        ('{"name": "Ada", "age": 3', {"name": "Ada", "age": 3}),
        ('{"name": "Ada", "ag', {"name": "Ada"}),
        ('{"name": "Ada", "tags": ["x", ', {"name": "Ada", "tags": ["x"]}),
        ('{"a": {"b": tr', {"a": {}}),
        ("nothing yet", None),
    ],
)
def test_a_partial_answer_is_the_object_so_far(prefix: str, partial: Any) -> None:
    """Rule: json.delta carries the object as far as it is known, never a guess."""
    assert schema.partial(prefix) == partial
