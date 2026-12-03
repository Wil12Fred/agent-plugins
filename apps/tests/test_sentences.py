"""Every coded sentence of a package and its translations, checked against each other.

A package makes each sentence in English with a code (:mod:`opscore.said`) and lists the other
languages in its ``messages`` module. Nothing at run time notices a code with no translation:
the operator would simply start reading English.
"""

from __future__ import annotations

import ast
from pathlib import Path
from string import Formatter

import pytest

APPS = Path(__file__).resolve().parents[1]
PACKAGES = ("terminals", "claude-sessions", "codex-sessions")
FROM_THE_CALLER = {"command"}


def codes(source: str) -> dict[str, set[str]]:
    """``{code: param names}`` of every ``said(...)`` / ``Said(...)`` in ``source``."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(source)):
        named = isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("said", "Said")
        if not named or not isinstance(node, ast.Call) or len(node.args) < 2:
            continue
        if isinstance(node.args[1], ast.Constant):
            found[str(node.args[1].value)] = {str(k.arg) for k in node.keywords}
    return found


def catalogue(source: str) -> dict[str, str]:
    """The package's own ``ES`` entries."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "ES":
            assert isinstance(node.value, ast.Dict)
            pairs = zip(node.value.keys, node.value.values, strict=True)
            return {ast.literal_eval(k): ast.literal_eval(v) for k, v in pairs if k is not None}
    raise AssertionError("no ES catalogue")


def read(package: str) -> tuple[dict[str, set[str]], dict[str, str]]:
    made: dict[str, set[str]] = {}
    files = sorted((APPS / package / "src").rglob("*.py"))
    for path in files:
        made |= codes(path.read_text(encoding="utf-8"))
    [messages] = [p for p in files if p.name == "messages.py"]
    return made, catalogue(messages.read_text(encoding="utf-8"))


@pytest.mark.parametrize("package", PACKAGES)
def test_every_sentence_is_translated_and_every_translation_is_said(package: str) -> None:
    made, translated = read(package)
    assert made, "no coded sentence found, so nothing was checked"
    assert set(made) == set(translated)


@pytest.mark.parametrize("package", PACKAGES)
def test_a_translation_uses_only_what_its_sentence_carries(package: str) -> None:
    """Rule: a name the sentence does not carry would leave the operator reading English."""
    made, translated = read(package)
    for code, template in translated.items():
        names = {name for _, name, _, _ in Formatter().parse(template) if name}
        assert names <= made[code] | FROM_THE_CALLER, code


def test_the_scan_finds_codes_and_ignores_plain_calls() -> None:
    """Control."""
    assert codes('said("a {x}", "p.a", x=1); Said("b", "p.b"); Said("c"); said(t, c)') == {
        "p.a": {"x"},
        "p.b": set(),
    }
