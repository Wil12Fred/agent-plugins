"""The scanner: nothing in a comment or a string is read as code, and lines stay true."""

from __future__ import annotations

from codemap.source import Source, template_text


def test_a_comment_is_blank_in_both_views_and_its_newlines_are_kept() -> None:
    """Rule: a pattern cannot match inside a comment, and an offset after a block comment
    still names the line of the file. Control: the code after the comment is untouched."""
    text = "/* app.get('/a',\n h) */\napp.get('/b', h); // app.get('/c')\n"
    src = Source("f.js", text)
    assert "app.get('/a'" not in src.code and "app.get('/c'" not in src.code
    assert "app.get('/b', h);" in src.code
    assert len(src.code) == len(text) == len(src.skeleton)
    assert src.line(text.index("app.get('/b'")) == 3


def test_a_string_is_emptied_in_the_skeleton_and_read_back_by_its_quote() -> None:
    """Rule: code written inside a string is not code; the string's text is still known from
    the offset of its quote. Control: the call around it is in the skeleton as written."""
    text = "log(\"app.get('/x')\", 'it\\'s')"
    src = Source("f.js", text)
    assert "app.get" not in src.skeleton
    assert src.skeleton.startswith('log("')
    first = src.literal_at(4)
    assert first is not None and first.value == "app.get('/x')"
    second = src.literal_at(text.index("'it"))
    assert second is not None and second.value == "it's"


def test_a_regex_literal_with_a_quote_does_not_open_a_string() -> None:
    """Rule: a slash after an operator opens a regex, so a quote in it does not swallow the
    code that follows; a slash after a value divides. Control: the division keeps its code."""
    text = "const r = /['\"]/g; app.get('/y', h);\nconst half = total / 2; app.get('/z', h);"
    src = Source("f.js", text)
    assert "app.get(" in src.skeleton.split("\n")[0]
    assert "total / 2" in src.skeleton
    assert {lit.value for lit in src.literals.values()} >= {"/y", "/z"}


def test_a_template_keeps_its_nested_expressions_and_says_it_is_computed() -> None:
    """Rule: a template with ``${}`` is computed and its expressions are known, braces and
    backticks nested in them included. Control: a template without one is not computed."""
    text = "a(`/x/${f({ b: `${c}` })}/y`); b(`/plain`);"
    src = Source("f.js", text)
    lit = src.literal_at(2)
    assert lit is not None and lit.computed
    shown, exprs = template_text(lit.value)
    assert exprs == ["f({ b: `${c}` })"] and shown.endswith("/y")
    plain = src.literal_at(text.index("`/plain"))
    assert plain is not None and not plain.computed
