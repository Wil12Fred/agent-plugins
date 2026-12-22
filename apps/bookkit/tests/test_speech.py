"""The rules that say a formula in words: deterministic, in English and Spanish, and honest
about what they cannot say."""

from __future__ import annotations

import pytest

from bookkit.speech import formulas, say, say_prose

READINGS = [
    # The owner's examples: a function by what it is, a power by its name.
    ("O(n)", "big O of n", "O grande de n"),
    ("n^3", "n cubed", "n al cubo"),
    ("Θ(log n)", "theta of log n", "theta de log de n"),
    ("x^2", "x squared", "x al cuadrado"),
    ("2^k", "2 to the power k", "2 elevado a k"),
    ("Ω(n)", "big omega of n", "omega grande de n"),
    ("o(n)", "little o of n", "o pequeña de n"),
    ("O(n log n)", "big O of n log n", "O grande de n log de n"),
    ("sqrt(x)", "the square root of x", "la raíz cuadrada de x"),
    ("ln(x)", "the natural log of x", "el logaritmo natural de x"),
    ("log2 n", "log base 2 of n", "logaritmo en base 2 de n"),
    ("a/b", "a over b", "a entre b"),
    ("1/2", "one half", "un medio"),
    ("x <= y", "x is less than or equal to y", "x es menor o igual que y"),
    ("α ≥ 1", "alpha is greater than or equal to 1", "alfa es mayor o igual que 1"),
    ("a != b", "a is not equal to b", "a es distinto de b"),
    ("x -> 0", "x tends to 0", "x tiende a 0"),
    ("x_i", "x sub i", "x subíndice i"),
    ("x ± 1", "x plus or minus 1", "x más o menos 1"),
    ("n!", "n factorial", "n factorial"),
    ("|x|", "the absolute value of x", "el valor absoluto de x"),
    ("|T|", "the size of T", "el tamaño de T"),
    (
        "[0, 1)",
        "the interval from 0, included, to 1, excluded",
        "el intervalo de 0, incluido, a 1, excluido",
    ),
    ("∞", "infinity", "infinito"),
    ("f'(x)", "f prime of x", "f prima de x"),
    ("dL/dv", "the derivative of L with respect to v", "la derivada de L respecto de v"),
    (
        "d/dx x^5",
        "the derivative with respect to x of x to the power 5",
        "la derivada respecto de x de x elevado a 5",
    ),
    (
        "sum_{i=1}^{n} a_i",
        "the sum from i equals 1 to n of a sub i",
        "la suma desde i igual a 1 hasta n de a subíndice i",
    ),
    (
        "lim_{x->0} f(x)",
        "the limit as x tends to 0 of f of x",
        "el límite cuando x tiende a 0 de f de x",
    ),
    ("(x + h)^2", "the quantity x plus h, squared", "la cantidad x más h, al cuadrado"),
    ("n(n+1)/2", "n times the quantity n plus 1, over 2", "n por la cantidad n más 1, entre 2"),
    ("||grad f||", "the norm of the gradient of f", "la norma del gradiente de f"),
    ("1e-3", "1 times 10 to the power minus 3", "1 por 10 elevado a menos 3"),
    ("a[i]", "a at i", "a en i"),
    ("node.next", "node dot next", "node punto next"),
    ("find_min()", "find min", "find min"),
    ("count += 1", "count is increased by 1", "count se incrementa en 1"),
    ("hash table", "hash table", "hash table"),
    (
        "lim_{x->a+}",
        "the limit as x tends from the right to a",
        "el límite cuando x tiende por la derecha a a",
    ),
]


@pytest.mark.parametrize(("formula", "en", "es"), READINGS)
def test_a_formula_is_said_in_words(formula: str, en: str, es: str) -> None:
    """Rule: a formula is read by what it means, in the book's language: "O(n)" is "big O of
    n", never "O parenthesis n"; "n^3" is "n cubed" and "n al cubo"."""
    for lang, expected in (("en", en), ("es", es)):
        said = say(formula, lang)
        assert said.confident, (formula, lang, said.reason)
        assert said.text == expected, (formula, lang)


def test_no_reading_says_a_bracket_or_a_caret() -> None:
    """Rule: what the voice hears has no symbol in it: the readings above hold none of the
    characters a formula is written with."""
    for formula, _, _ in READINGS:
        for lang in ("en", "es"):
            text = say(formula, lang).text
            assert not set(text) & set("()[]{}^_|!<>=√∞Θ"), (formula, lang, text)


@pytest.mark.parametrize(
    "formula",
    ["00-contents.md", "file#number", "10 4 -", "__builtin_ffs(~k)", "x = 'a'", "a[1:3]"],
)
def test_what_the_rules_cannot_say_is_unsaid(formula: str) -> None:
    """Rule: a file name, an unknown symbol, a formula that does not parse (postfix
    notation), a string or a slice is not said confidently: it goes to the writer, with the
    rules' best effort as its reading."""
    said = say(formula, "en")
    assert not said.confident and said.reason
    assert said.text


def test_a_language_without_rules_reads_nothing_confidently() -> None:
    """Rule: the rules speak English and Spanish; a formula in another language is unsaid,
    never read with English words."""
    said = say("O(n)", "fr")
    assert not said.confident and "fr" in said.reason
    assert say("O(n)", "es").confident  # the control


def test_formulas_in_prose_are_found_and_words_are_left_alone() -> None:
    """Rule: in prose, a run of math with a sure sign of a formula is read; words, a dash, an
    article and "node(s)" are prose."""
    prose = (
        "Take Φ = 2n - c. The cost is O(1) per append, and n - 1 nodes remain; a word(s) - here."
    )
    found = [prose[a:b] for a, b in formulas(prose)]
    assert found == ["Φ = 2n - c", "O(1)", "n - 1"]
    text, said = say_prose(prose, "en")
    assert text == (
        "Take phi equals 2 n minus c. The cost is big O of 1 per append, and n minus 1 nodes "
        "remain; a word(s) - here."
    )
    assert all(s.confident for _, s in said)


def test_a_formula_in_prose_keeps_its_bracket_and_drops_the_sentences() -> None:
    """Rule: the run ends where its brackets close ("O(n log 100)") and leaves the sentence's
    quotes and full stop to the prose."""
    prose = 'A heap of size 100 gives "O(n log 100)". Then floor(log2 i) + 1 bits.'
    found = [prose[a:b] for a, b in formulas(prose)]
    assert found == ["O(n log 100)", "floor(log2 i) + 1"]


def test_the_map_wins_over_the_rules_in_prose() -> None:
    """Rule: a formula the book's map knows is read the map's way."""
    text, said = say_prose("It costs O(1).", "en", {"O(1)": "constant time"}.get)
    assert text == "It costs constant time."
    assert said[0][1].confident


def test_the_same_formula_always_reads_the_same() -> None:
    """Rule: the rules are deterministic: a book's spoken text is the same every time."""
    assert {say("sum_{i=1}^{m} a_i^2 / (1 + α)", "en").text for _ in range(5)} == {
        say("sum_{i=1}^{m} a_i^2 / (1 + α)", "en").text
    }
