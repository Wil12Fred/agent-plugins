"""The rules that say a formula in words: deterministic, in English and Spanish, and honest
about what they cannot say."""

from __future__ import annotations

import pytest

from bookkit.speech import formulas, say, say_prose, without_ipa

READINGS = [
    # The owner's examples: a function by what it is, a power by its name.
    ("O(n)", "big O of n", "O grande de n"),
    ("n^3", "n cubed", "n al cubo"),
    ("Θ(log n)", "theta of log n", "theta de logaritmo de n"),
    ("x^2", "x squared", "x al cuadrado"),
    ("2^k", "2 to the power k", "2 elevado a k"),
    ("Ω(n)", "big omega of n", "omega grande de n"),
    ("o(n)", "little o of n", "o pequeña de n"),
    ("O(n log n)", "big O of n log n", "O grande de n logaritmo de n"),
    ("sqrt(x)", "the square root of x", "la raíz cuadrada de x"),
    ("ln(x)", "the natural log of x", "el logaritmo natural de x"),
    ("ln x", "the natural log of x", "logaritmo natural de x"),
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
    text, said = say_prose("It costs O(1).", "en", {"O(1)": "constant time"})
    assert text == "It costs constant time."
    assert said[0][1].confident


def test_the_same_formula_always_reads_the_same() -> None:
    """Rule: the rules are deterministic: a book's spoken text is the same every time."""
    assert {say("sum_{i=1}^{m} a_i^2 / (1 + α)", "en").text for _ in range(5)} == {
        say("sum_{i=1}^{m} a_i^2 / (1 + α)", "en").text
    }


FIXED = [
    # Unicode superscripts and subscripts are powers and subscripts, never symbols.
    ("n²", "n squared", "n al cuadrado"),
    ("n³", "n cubed", "n al cubo"),
    ("x₁", "x sub 1", "x subíndice 1"),
    ("πr²", "pi r squared", "pi r al cuadrado"),
    ("2πr", "2 pi r", "2 pi r"),
    # A bracket after a minus keeps its meaning.
    ("a - (b - c)", "a minus the quantity b minus c", "a menos la cantidad b menos c"),
    ("-(a+b)", "minus the quantity a plus b", "menos la cantidad a más b"),
    # Arrows: a limit tends, a production or a mapping goes, a pointer has an arrow.
    ("E → E + T", "E goes to E plus T", "E va a E más T"),
    ("X -> Y", "X goes to Y", "X va a Y"),
    ("p->next", "p arrow next", "p flecha next"),
    ("n → ∞", "n tends to infinity", "n tiende a infinito"),
    ("4096 -> 1024", "4096 goes to 1024", "4096 va a 1024"),
    # Code is not calculus.
    ("static int x", "static int x", "static int x"),
    ("1 << k", "1 shifted left by k", "1 desplazado a la izquierda en k"),
    ("3 ^ 2 = 1", "3 xor 2 equals 1", "3 xor 2 es igual a 1"),
    ("log* n", "log star of n", "logaritmo iterado de n"),
    ("pthread_mutex_t", "pthread mutex t", "pthread mutex t"),
    ("__builtin_ctz", "builtin ctz", "builtin ctz"),
    # Bounds, inverses, expectations, sets and logic.
    (
        "∫_0^1 f(x) dx",
        "the integral from 0 to 1 of f of x d x",
        "la integral desde 0 hasta 1 de f de x d x",
    ),
    (
        "(O - E)^2 / E",
        "the quantity O minus E, squared over E",
        "la cantidad O menos E, al cuadrado entre E",
    ),
    ("E[X]", "the expected value of X", "el valor esperado de X"),
    ("f^{-1}(x)", "f inverse of x", "f inversa de x"),
    ("[3, 1]", "the list 3, 1", "la lista 3, 1"),
    ("a.b.c", "a dot b dot c", "a punto b punto c"),
    ("1,000", "1000", "1000"),
    ("O(n)-time", "big O of n time", "O grande de n time"),
    ("A ⊆ B", "A is a subset of B", "A es subconjunto de B"),
    ("A ∪ B", "A union B", "A unión B"),
    ("⌊n/2⌋", "the floor of the quantity n over 2", "el piso de la cantidad n entre 2"),
    ("∀x ∈ S: P(x)", "for all x in S, P of x", "para todo x en S, P de x"),
    (
        "∃y ∀x [(x ∨ y) ∧ ¬x]",
        "there exists y, for all x, the quantity x or y, and not x",
        "existe y, para todo x, la cantidad x o y, y no x",
    ),
    # Spanish reads log alike everywhere, and a decimal point as a word.
    ("n log n", "n log n", "n logaritmo de n"),
    ("1.5", "1.5", "1 punto 5"),
    ("K_n has (n-1)!/2", "K sub n has the quantity n minus 1, factorial over 2", None),
]


@pytest.mark.parametrize(("formula", "en", "es"), FIXED)
def test_symbols_are_read_by_what_they_mean(formula: str, en: str, es: str | None) -> None:
    """Rule: ``n³`` is "n cubed", never "n³"; a bracket after a minus is "the quantity";
    ``->`` tends only to a value; ``int``, ``<<`` and a spaced ``^`` in code are a type, a
    shift and an exclusive or; and a set, logic or bound symbol is a word."""
    for lang, expected in (("en", en), ("es", es)):
        if expected is None:
            continue
        said = say(formula, lang)
        assert said.confident, (formula, lang, said.reason)
        assert said.text == expected, (formula, lang)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("sqrt(a+b)", "sqrt(a)+b"),
        ("n^(k+1)", "n^k+1"),
        ("2^(n-1)", "2^n-1"),
        ("x_{i+1}", "x_i+1"),
        ("(log n)^2", "log n^2"),
        ("sum (a_i+b)", "sum a_i + b"),
        ("sqrt(a+b)+c", "sqrt(a+b+c)"),
    ],
)
def test_where_a_formula_ends_is_heard(one: str, other: str) -> None:
    """Rule: two formulas that differ in where a root, an exponent, a subscript or a sum
    ends never read the same: a compound last part is "the quantity", closed by "end of"
    when more follows."""
    for lang in ("en", "es"):
        assert say(one, lang).text != say(other, lang).text, (one, other, lang)
    assert say("sqrt(a+b)+c", "en").text == (
        "the square root of the quantity a plus b, end of quantity, plus c"
    )
    assert say("n^(k+1)", "en").text == "n to the power the quantity k plus 1"


@pytest.mark.parametrize(
    ("prose", "en"),
    [
        ("It costs n³ steps.", "It costs n cubed steps."),
        (
            "every string w ∈ L with |w| ≥ p",
            "every string w is in L with the absolute value of w is greater than or equal to p",
        ),
        ("Compute x**2 and y**2 now.", "Compute x squared and y squared now."),
        ("a*b*c is a product", "a times b times c is a product"),
        ("y = mx + b is a line", "y equals mx plus b is a line"),
        ("The cost alpha + n * beta here", "The cost alpha plus n times beta here"),
        ("so n * (1/n) = 1 here", "so n times the quantity 1 over n, equals 1 here"),
        (
            "it is 7! / (4! 3!) ways",
            "it is 7 factorial over the quantity 4 factorial 3 factorial ways",
        ),
        ("Use pthread_mutex_t here.", "Use pthread mutex t here."),
        ("so lim g != 0 holds", "so the limit of g is not equal to 0 holds"),
        ("text → embedding", "text goes to embedding"),
        ("costs O(n log n)-time overall", "costs big O of n log n-time overall"),
        ("Wow! It works.", "Wow! It works."),
    ],
)
def test_formulas_in_prose_leave_no_symbol(prose: str, en: str) -> None:
    """Rule: set and logic symbols, superscripts, ``**`` and ``*`` between letters, and a
    word joined to a formula by ``=``, ``+`` or ``*`` are read; an exclamation is prose."""
    text, found = say_prose(prose, "en")
    assert text == en
    assert all(s.confident for _, s in found), found


def test_a_symbol_left_in_prose_is_unsaid() -> None:
    """Rule: a symbol no formula takes (a lone ``|``, a stray ``*``) is listed as not said,
    never passed to the voice silently."""
    _, found = say_prose("a grammar A | B and C* here", "en")
    assert [(f, s.confident) for f, s in found] == [("|", False), ("C*", False)]


def test_a_map_key_is_found_anywhere_in_prose() -> None:
    """Rule: the map's key is matched in the prose as written, even where the rules would
    see a longer or a shorter formula."""
    words = {"y = mx + b": "the line's equation", "n log n": "n log n, the sorting cost"}
    text, found = say_prose("Here y = mx + b holds and n log n grows.", "en", words)
    assert text == "Here the line's equation holds and n log n, the sorting cost grows."
    assert all(s.confident for _, s in found)


@pytest.mark.parametrize(
    ("prose", "said"),
    [
        # A transcription is not read; the word it transcribes stays.
        ("Say cat /kæt/ with a short vowel.", "Say cat with a short vowel."),
        # A list of them leaves no empty places, and a parenthesis holding one goes whole.
        (
            "I don't know has three common forms: /aɪ dəʊnt nəʊ/, /aɪ dəʊn nəʊ/ and /aɪdənəʊ/ "
            "(American /oʊ/ for /əʊ/).",
            "I don't know has three common forms.",
        ),
        # An exercise's transcription with its gaps.
        ("cars /kɑː{{1}}/ - lamps /læmp{{2}}/", "cars - lamps"),
        ("Water /ˈwɔːtə/ (UK) differs.", "Water (UK) differs."),
    ],
)
def test_an_ipa_transcription_is_not_read(prose: str, said: str) -> None:
    """Rule: a voice reads IPA letter by letter, which no listener can follow (and the
    audiobook's duration guard refuses): a /…/ span with an IPA letter is left out."""
    assert without_ipa(prose) == said
    assert say_prose(prose, "en")[0] == said


@pytest.mark.parametrize(
    "prose",
    [
        "The -ed ending sounds /t/ here.",
        "Use and/or here.",
        "See /usr/bin/ and 3/4.",
        "No (slashes), really.",
    ],
)
def test_slashes_without_ipa_are_left_as_they_are(prose: str) -> None:
    assert without_ipa(prose) == prose


def test_a_transcription_the_map_knows_is_read_the_maps_way() -> None:
    words = {"/kæt/": "cat, with the vowel of trap"}
    assert without_ipa("Say /kæt/ now.", words) == "Say /kæt/ now."
    assert say_prose("Say /kæt/ now.", "en", words)[0] == "Say cat, with the vowel of trap now."
