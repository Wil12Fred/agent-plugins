"""A sentence that keeps what it is made of."""

from __future__ import annotations

import copy
import json

from opscore.said import Said, said


def test_a_said_is_an_ordinary_string_that_remembers_its_code() -> None:
    """Rule: whoever does not translate reads it, compares it and serialises it as before."""
    inner = said("no route to {pid}", "t.no_route", pid=7)
    outer = said("not typed: {info}", "t.not_typed", info=inner)
    assert outer == "not typed: no route to 7"
    assert (outer.code, outer.params) == ("t.not_typed", {"info": inner})
    assert outer.params["info"].code == "t.no_route"
    assert json.dumps({"x": outer}) == '{"x": "not typed: no route to 7"}'


def test_a_copy_keeps_the_code() -> None:
    """``dataclasses.asdict`` copies deeply; a copy that lost its code would lose its language."""
    again = copy.deepcopy(Said("x", "t.x", n=1))
    assert (again, again.code, again.params) == ("x", "t.x", {"n": 1})


def test_a_plain_string_has_no_code() -> None:
    """Control: an answer written by a model is never taken for one of our sentences."""
    assert not hasattr("x", "code") and Said("x").code == ""
