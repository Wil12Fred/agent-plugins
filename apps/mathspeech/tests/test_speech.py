"""The rules that say a formula in words: deterministic, in English and Spanish, and honest
about what they cannot say."""

from __future__ import annotations

import pytest

from mathspeech import Said, broken_by_ipa, formulas, say, say_prose, without_ipa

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
    ("1e-3", "10 to the power minus 3", "10 elevado a menos 3"),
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
    _, found = say_prose("a grammar A | B and rule 5* here", "en")
    assert [(f, s.confident) for f, s in found] == [("|", False), ("5*", False)]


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


# --- what a voice skipped or misread in silence ------------------------------------------


@pytest.mark.parametrize(
    ("prose", "lang", "said"),
    [
        # U+2212 is a minus wherever it stands; a voice says nothing for it.
        ("so 5 − 2 is left", "en", "so 5 minus 2 is left"),
        ("quedan n−1 pasos", "es", "quedan n menos 1 pasos"),
        ("the total cost − fixed cost", "en", "the total cost minus fixed cost"),
        # Control: an ASCII dash between words is prose's.
        ("a word - here - stays", "en", "a word - here - stays"),
        # A spaced dot multiplies between math, and separates prose.
        ("100 + 0.5 · 10 = 105", "en", "100 plus 0.5 times 10 equals 105"),
        ("Chapter 7 · Memory", "en", "Chapter 7 · Memory"),
        # A signal's sample, not a note in brackets.
        ("the sample x[n − 1] is", "en", "the sample x at n minus 1 is"),
        ("la muestra x[n] es", "es", "la muestra x en n es"),
        ("as the source says[3] and see [n]", "en", "as the source says[3] and see [n]"),
    ],
)
def test_a_sign_a_voice_skips_is_said_in_prose(prose: str, lang: str, said: str) -> None:
    """Rule: a minus sign, a product's dot and an index passed into the spoken text as
    symbols and nothing reported them, so a listener heard "5 2"."""
    read, found = say_prose(prose, lang)
    assert read == said
    assert all(s.confident for _, s in found)


def test_a_dot_beside_one_formula_is_not_said_in_silence() -> None:
    """Rule: a product or a separator? The rules cannot tell, so the writer is asked."""
    assert [s.confident for f, s in say_prose("so x^2 · area is", "en")[1] if f == "·"] == [False]
    assert say_prose("Memory · Part two", "en")[1] == []


@pytest.mark.parametrize(
    ("formula", "en", "es"),
    [
        (
            "∇_x f(x)",
            "the gradient with respect to x of f of x",
            "el gradiente respecto de x de f de x",
        ),
        (
            "∇_θ L",
            "the gradient with respect to theta of L",
            "el gradiente respecto de theta de L",
        ),
        ("∇_x", "the gradient with respect to x", "el gradiente respecto de x"),
        ("∇f", "the gradient of f", "el gradiente de f"),  # control
    ],
)
def test_a_gradient_s_subscript_is_its_variable(formula: str, en: str, es: str) -> None:
    """Rule: ``∇_x f`` was read "the gradient of x f", another formula."""
    assert (say(formula, "en").text, say(formula, "es").text) == (en, es)


@pytest.mark.parametrize(
    ("prose", "said"),
    [
        ("Cuesta O(n) y (n - 1) pasos", "Cuesta O grande de n y n menos 1 pasos"),
        ("Si a = 1 o (b = 2)", "Si a es igual a 1 o b es igual a 2"),
        ("T va de (3, 1) a (0, 2 + 1) ya", "T va de (3, 1) a el par 0, 2 más 1 ya"),
        # Control: the variable y, after an operator, before one, or called.
        ("La salida y(t) = 2", "La salida y de t es igual a 2"),
        ("con x + y = 3", "con x más y es igual a 3"),
    ],
)
def test_a_spanish_conjunction_before_a_bracket_is_not_a_factor(prose: str, said: str) -> None:
    """Rule: "O(n) y (n - 1)" was read "y por la cantidad n menos 1", y times a bracket."""
    assert say_prose(prose, "es")[0] == said


def test_in_english_y_before_a_bracket_is_the_variable() -> None:
    said = say_prose("so O(n) y (n - 1) here", "en")[0]
    assert said == "so big O of n y times the quantity n minus 1 here"


def test_a_decimal_without_its_zero_is_read_as_written() -> None:
    """Rule: an answer written ``.5`` had no reading, and a map key for it broke ``0.5``. It
    is "point 5", not "0.5": a text warns that ``.4 mg`` is not ``0.4 mg``."""
    assert say(".5", "en") == Said("point 5", True)
    assert say("-.25", "es").text == "menos punto 25"
    assert say_prose("It is .5, not 1.", "en")[0] == "It is point 5, not 1."
    assert say("node.next", "en").text == "node dot next"  # control: a member's dot
    assert not say(".5x", "en").confident
    # an address's last numbers, from one to the other: never a subtraction
    assert say_prose("Range: .128 - .191", "en")[0] == "Range: .128 - .191"


@pytest.mark.parametrize(
    ("prose", "said"),
    [
        ("the sum of a[l..r] is", "the sum of a at l to r is"),
        ("Cov(X, Y) = E[XY] - 1", "Cov of X, Y equals the expected value of XY minus 1"),
        ("the optimum w* is", "the optimum w star is"),
    ],
)
def test_a_formula_the_new_signs_reach_is_read_whole(prose: str, said: str) -> None:
    read, found = say_prose(prose, "en")
    assert read == said
    assert all(s.confident for _, s in found)


def test_what_stands_beside_a_mapped_formula_is_read() -> None:
    """Rule: a formula the map says a part of is not left in symbols around that part: the
    map's words stay, and the operators beside them are read."""
    words = {"Pr[M(D)]": "the chance", "gcd(a, b)": "the gcd", "lcm(a, b)": "the lcm"}
    read, found = say_prose("so Pr[M(D)] ≤ e^ε here", "en", words)
    assert read == "so the chance less than or equal to e to the power epsilon here"
    assert all(s.confident for _, s in found)
    assert say_prose("as gcd(a, b) · lcm(a, b) is", "en", words)[0] == "as the gcd times the lcm is"
    # control: words around an operator the map reads stay words
    said = say_prose("subject + was/were + participle", "en", {"+": "plus"})[0]
    assert said == "subject plus was/were plus participle"


def test_a_call_in_code_is_not_taken_as_a_formula() -> None:
    """Control for ``Cov(X, Y) =``: a call that ends the run stays as it is written, which is
    how an app that reads chat aloud tells code from a formula."""
    assert formulas("send(pid, keys=True)") != [(0, 20)]
    assert formulas("Cov(X, Y) = 1") == [(0, 13)]


@pytest.mark.parametrize(
    "prose", ["shared (45 CFR 164.502(e)) here", "M = L (low rank) + S (sparse) here"]
)
def test_a_bracket_of_prose_is_not_a_call_s(prose: str) -> None:
    """Control for ``Cov(X, Y) =``: a formula never takes a bracket that opens on prose."""
    assert prose.split("(")[0] + "(" in say_prose(prose, "en")[0].replace("equals", "=")


def test_a_map_key_written_without_a_formula_s_marks_is_still_found() -> None:
    """Rule: maps were written from text that had lost a pair of underscores to emphasis;
    the formula now keeps them, and its words are still the map's."""
    words = {"‖x‖2 ≤ ‖x‖1": "the 2-norm is at most the 1-norm", "ab": "a b"}
    assert say_prose("So ‖x‖_2 ≤ ‖x‖_1.", "en", words)[0] == "So the 2-norm is at most the 1-norm."
    assert say_prose("the a_b", "en", {"ab": "x"})[0] != "the x"  # control: only a formula


def test_a_map_key_is_never_found_inside_a_longer_decimal() -> None:
    words = {".5": "one half", "x = 0": "x is zero"}
    assert say_prose("0.5 and .5", "en", words)[0] == "0.5 and one half"
    assert say_prose("x = 0.5 or x = 0.", "en", words)[0] == "x equals 0.5 or x is zero."


@pytest.mark.parametrize(
    ("prose", "found"),
    [
        ("Short /ɪ/ and /ʊ/ have no mark.", ["Short /ɪ/ and /ʊ/ have"]),
        ("/ɪ/ is short.", ["/ɪ/ is"]),
        ("The word is /ʃiːp/.", ["is /ʃiːp/"]),
        # Controls: a word's gloss, a list after its colon, a parenthesis, one the map says.
        ("Say cat /kæt/ with a short vowel.", []),
        ("It has common forms: /ə/, /ən/ and /ænd/.", []),
        ("Weak forms (/ə/ and /ən/) are short.", []),
        ("The ending is /ɪd/.", []),
    ],
)
def test_a_sentence_that_needs_its_transcription_is_found(prose: str, found: list[str]) -> None:
    """Rule: taking a transcription out may take a sentence's noun ("Short and have no
    mark."): the place is listed, so a writer gives it words."""
    assert broken_by_ipa(prose, {"/ɪd/": "id"}) == found


@pytest.mark.parametrize(
    ("text", "es", "en"),
    [
        (
            "16.5 / 2 = 8 %",
            "16 punto 5 entre 2 es igual a 8 por ciento",
            "16.5 over 2 equals 8 percent",
        ),
        ("10 % + 5 %", "10 por ciento más 5 por ciento", "10 percent plus 5 percent"),
        ("-7 % 3 = 2", "menos 7 módulo 3 es igual a 2", "minus 7 mod 3 equals 2"),
        ("n % 2 == 0", "n módulo 2 es igual a 0", "n mod 2 equals 0"),
        ("5 % - 10 %", "5 % - 10 %", "5 % - 10 %"),
        ("0.4 % w/w of it", "0.4 % w/w of it", "0.4 % w/w of it"),
    ],
)
def test_a_percent_sign_is_modulo_only_between_two_operands(text: str, es: str, en: str) -> None:
    """Rule: "%" after a number is a percentage unless an operand follows it, spaced as the
    one before; "= 16,5 %" was said "módulo". Prose keeps its sign, which a voice reads."""
    assert say_prose(text, "es")[0] == es
    assert say_prose(text, "en")[0] == en


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("entre 0,5 % y 2 %", "entre 0 punto 5 % y 2 %"),
        ("hasta el 5 % o más", "hasta el 5 % o más"),
        ("3 + 0,5 = 3,5 %", "3 más 0 punto 5 es igual a 3 punto 5 por ciento"),
        ("(0,5 + 1)/2", "la cantidad 0 punto 5 más 1, entre 2"),
        ("x = 0,125", "x es igual a 0 punto 125"),
        ("x = 90,000", "x es igual a 90000"),
        ("f(1,2)", "f de 1, 2"),
        ("mide 1,70 m, y 1,2,3", "mide 1 punto 70 m, y 1,2,3"),
        ("las aristas (1,2) y [0,2)", "las aristas (1,2) y [0,2)"),
        ("x = 1,2,3", "x es igual a 1, 2, 3"),
    ],
)
def test_a_spanish_decimal_comma_is_one_number(text: str, said: str) -> None:
    """Rule: "0,5" in Spanish is one number, "0 punto 5" as 0.5 is, never "0, 5"; a comma that
    parts arguments or a list still does, and one of thousands is still dropped."""
    assert say_prose(text, "es")[0] == said


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("code J1100 is", "code J 1 1 0 0 is"),
        ("Z00.00, S72.001A.", "Z 0 0 point 0 0, S 7 2 point 0 0 1 A."),
        ("H2O at A4, V1.0, AB1234, T1110.003", "H2O at A4, V1.0, AB1234, T1110.003"),
    ],
)
def test_a_classifications_code_is_said_by_character(text: str, said: str) -> None:
    """Rule: a letter and digits of a code's shape are said one by one (a voice says "J eleven
    hundred"); other names with digits are left. The spoken map's own form comes first."""
    assert say_prose(text, "en")[0] == said
    assert say_prose("code J1100", "en", {"J1100": "dexamethasone"})[0] == "code dexamethasone"


def test_thousands_in_a_calculation_between_brackets_are_one_number() -> None:
    """Rule: "(720,000 - 300,000) / 300,000" was said "the pair 720, 000 minus…". Control: a
    pair, an interval and a call's arguments keep their comma."""
    text = "(720,000 - 300,000) / 300,000"
    assert say(text, "en").text == "the quantity 720000 minus 300000, over 300000"
    assert say("(1,100)", "en").text == "the pair 1, 100"
    assert say("f(1,100)", "en").text == "f of 1, 100"


def test_a_path_is_said_with_its_slashes() -> None:
    """Rule: a voice skips a path's slashes, and the map's "/cart/" was read inside
    "/cart/checkout" ("slashcheckout"). Control: a transcription, a unit and "and/or" are
    left, and the map's key is still read where it stands alone."""
    said = say_prose("Fetch /cart/checkout, /a-b and /etc/app.conf.", "en")[0]
    assert said == "Fetch slash cart slash checkout, /a-b and slash etc slash app dot conf."
    words = {"/cart/": "slash cart slash"}
    assert say_prose("venv/bin and /bin", "en", words)[0] == "venv/bin and slash bin"
    said = say_prose("/cart/ and /cart/checkout", "en", words)[0]
    assert said == "slash cart slash and slash cart slash checkout"
    assert "equals slash home slash ana" in say_prose("PWD=/home/ana", "en")[0]
    assert say("/searching-for-parts", "es") == Said("barra searching-for-parts", True)
    for left in ("said /det/ here", "at 5 km/h", "and/or", "sí/no", "see https://x.example/a/bc"):
        assert say_prose(left, "en")[0] == left


def test_a_tilde_before_a_name_is_a_tilde() -> None:
    """Rule: "~all" is not "approximately all"; "~50" and "~n" still are approximate."""
    assert say("~all", "en").text == "tilde all"
    assert say("~50", "en").text == "approximately 50"
    assert say("~n", "en").text == "approximately n"


def test_a_calculation_after_a_number_keeps_its_brackets() -> None:
    """Rule: "is 2.00 (0.025 × 80)" was said "2.00 0.025 times 80", one number run into the
    other; a voice pauses at the bracket. Control: after a word it is read as before."""
    assert say_prose("is 2.00 (0.025 × 80).", "en")[0] == "is 2.00 (0.025 times 80)."
    assert say_prose("the total (3 + 2) is", "en")[0] == "the total 3 plus 2 is"


def test_a_letter_with_a_bar_or_a_hat_is_said() -> None:
    """Rule: the mark over a letter is read ("alpha bar"); a voice says nothing for it, and
    no narration could clear it. Control: an accented word is prose."""
    assert say_prose("Compute x_t from ᾱ_t and compare", "en")[0] == (
        "Compute x sub t from alpha bar sub t and compare"
    )
    assert say("ᾱ_t", "es").text == "alfa barra subíndice t"
    assert say("ᾱ_500", "es").text == "alfa barra subíndice 500"
    assert say("ε\u0302 = 0.5", "en") == Said("epsilon hat equals 0.5", True)
    assert say_prose("the mean x\u0304 is", "en")[0] == "the mean x bar is"
    assert say_prose("él está aquí", "es")[0] == "él está aquí"


@pytest.mark.parametrize("lang", ["en", "es"])
def test_a_contractions_apostrophe_is_never_a_prime(lang: str) -> None:
    """Rule: "(I've)" was said "I prime ve". An apostrophe of a contraction or a possessive is
    left to the voice, in prose and in a span. Control: a derivative keeps its prime, also
    before another letter."""
    for left in ("form (I've) here", "the A's (B's)", "(don't)", "(I'd)", "(I’ve)"):
        assert say_prose(left, lang)[0] == left
    plus = "plus" if lang == "en" else "más"
    assert say("I'm + adj", lang).text == f"I'm {plus} adj"
    assert "I'll" in say("I'll / I'd", lang).text and "I'd" in say("I'll / I'd", lang).text
    prime = "prime" if lang == "en" else "prima"
    for formula in ("f'(x)", "f'g + fg'", "u'v + uv'", "(f' + g)", "s' = 2", "d' + 1"):
        assert prime in say(formula, lang).text


@pytest.mark.parametrize(
    ("code", "en"),
    [
        ("src/lib", "src slash lib"),
        ("GET /orders/7", "GET slash orders slash 7"),
        ("GET /books/{id}", "GET slash books slash id"),
        ("application/json", "application slash json"),
        ("if (i < n)", "if the quantity i is less than n"),
        ("if len(w) > 3:", "if the length of w is greater than 3:"),
        ("x in (1, 2)", "x in the pair 1, 2"),
        ("(λx. λy. x) y", "the quantity lambda x dot lambda y dot x, applied to y"),
        ("λf. λx. f (f x)", "lambda f dot lambda x dot f applied to f x"),
        ("n/2", "n over 2"),
        ("log_{10/9} n", "log base 10 over 9 of n"),
        ("inf/inf", "infinity over infinity"),
        ("n (n + 1) / 2", "n times the quantity n plus 1, over 2"),
        ("w_j (x_j - m)", "w sub j times the quantity x sub j minus m"),
    ],
)
def test_code_in_a_span_is_not_multiplied_or_divided(code: str, en: str) -> None:
    """Rule: a path's slash is no division, nothing multiplies a keyword, and a lambda term is
    applied: "if (i < n)" was said "if times the quantity". Control: a formula written in a
    span, as books write them, is still one."""
    assert say(code, "en") == Said(en, True)


def test_c_sharp_is_said_by_its_name() -> None:
    """Rule: "C#" is "C sharp", in prose and in a span; a map's "#" was read inside it
    ("Chash"). Control: the "#" alone is still the map's, and a map's "C#" wins."""
    words = {"#": "almohadilla"}
    said = say_prose("en Java, C#, F# y el signo #", "es", words)[0]
    assert said == "en Java, C sharp, F sharp y el signo almohadilla"
    assert say("C#", "en") == Said("C sharp", True)
    assert say_prose("in C# here", "en", {"C#": "see sharp"})[0] == "in see sharp here"


def test_a_brace_of_code_is_not_a_set() -> None:
    """Rule: a template's double braces, a block and an initialiser are braces ("the set the
    set review"). Control: a set of numbers, and one of sets, are still sets."""
    assert say("{{ review.text }}", "es").text == "llaves dobles review punto text"
    assert say("{{ the user name }}", "en").text == "double braces the user name"
    assert say("{{ name|safe }}", "en").text == "double braces name, safe"
    assert say_prose("With {{ review.text }} the page", "en")[0] == (
        "With double braces review dot text the page"
    )
    assert "the set" not in say("if (a >= b) { x = x + 1; }", "en").text
    assert say("n = {case.n}", "en").text == "n equals braces case dot n"
    assert say("{1, 2, 3}", "en").text == "the set 1, 2, 3"
    assert "the set the set" in say("{{1, 2}, {3}}", "en").text


@pytest.mark.parametrize(
    ("code", "en", "es"),
    [
        ("List<int>", "List of int", "List de int"),
        ("Map<String, Integer>", "Map of String and Integer", "Map de String y Integer"),
        ("std::vector<double>", "std vector of double", "std vector de double"),
        ("vector<vector<int>>", "vector of vector of int", "vector de vector de int"),
        (
            "const vector<int>& v",
            "const vector of int reference v",
            "const vector de int referencia v",
        ),
        ("greater<>", "greater", "greater"),
        (
            "k<<<blocks, threads>>>(x)",
            "k launched with blocks and threads of x",
            "k lanzado con blocks y threads de x",
        ),
    ],
)
def test_a_generic_type_is_not_a_comparison(code: str, en: str, es: str) -> None:
    """Rule: "List<int>" was said "List less than int greater than"."""
    assert say(code, "en") == Said(en, True)
    assert say(code, "es") == Said(es, True)


def test_a_comparison_is_not_a_generic_type() -> None:
    """The control: signs between quantities, tags and named groups are not types."""
    assert say("a<b", "en").text == "a is less than b"
    assert say("a < b", "en").text == "a is less than b"
    assert "is less than" in say("a<b, c>d", "en").text
    for text in ("i<n && j>m", "0<x", "<b>hi</b>", r"\\g<name>", "Hello<br>"):
        assert " of " not in say(text, "en").text


@pytest.mark.parametrize(
    ("text", "en", "es"),
    [
        ("30 +- 2 x 5.3 h", "30 plus or minus 2 times 5.3 h", "30 más o menos 2 por 5 punto 3 h"),
        ("a 2 x 2 table", "a 2 by 2 table", "a 2 por 2 table"),
        (
            "X ~ N(0, 1) here",
            "X is distributed as N of 0, 1 here",
            "X se distribuye como N de 0, 1 here",
        ),
        ("is P(A | B).", "is P of A given B.", "is P de A dado B."),
        ("is P(A and B), so", "is P of A and B, so", "is P de A and B, so"),
        ("about ~50 of", "about approximately 50 of", "about aproximadamente 50 of"),
    ],
)
def test_the_signs_of_statistics(text: str, en: str, es: str) -> None:
    """Rule: "+-" is "plus or minus", an x between numbers a product or a size, "~" before a
    distribution "is distributed as", a bar inside P( ) "given", and an event keeps both its
    brackets ("P A and B)"). Control: "~" before a number is still approximate."""
    assert say_prose(text, "en")[0] == en
    assert say_prose(text, "es")[0] == es


def test_a_product_with_a_power_of_ten_is_not_a_size() -> None:
    """Rule: "2 x 1e6" is "2 times", not the "2 by" of a table."""
    assert say("2 x 1e6", "en").text == "2 times 10 to the power 6"


def test_a_variable_x_is_not_a_product() -> None:
    """The control of the product: an x that is a name, and a bar of absolute value."""
    assert say("f(x) = 2 x", "en").text == "f of x equals 2 x"
    assert say_prose("the value x 3 times", "en")[0] == "the value x 3 times"
    assert "given" not in say("f(|x|)", "en").text + say("open(A | B)", "en").text


def test_a_comma_of_three_decimals_is_read_by_its_text() -> None:
    """Rule: in Spanish text that writes decimals with a comma "2,131" is one, and "2.000" is
    two thousand: a t value was said "2131". Control: alone, or where decimals have a point,
    it is of thousands, as the English edition writes them."""
    assert say_prose("15 gl: 996,5 ± 2,131 × 1,5", "es")[0] == (
        "15 gl: 996 punto 5 más o menos 2 punto 131 por 1 punto 5"
    )
    assert say_prose("2.000 × 0,0015 = 3", "es")[0] == "2000 por 0 punto 0015 es igual a 3"
    assert say_prose("x = 2,131", "es")[0] == "x es igual a 2131"


def test_mu_is_mu_in_spanish() -> None:
    """Rule: "mi" is heard as the possessive."""
    assert say("N(mu, sigma)", "es").text == "N de mu, sigma"


@pytest.mark.parametrize(
    ("text", "lang", "said"),
    [
        (
            "int_0^2 x (2x - x^2) dx",
            "en",
            "the integral from 0 to 2 of x times the quantity 2 x minus x squared, d x",
        ),
        ("(a / N) x (a - 1)", "en", "the quantity a over N, times the quantity a minus 1"),
        (
            "P(sin lluvia y sin atasco) = 0,3",
            "es",
            "P de sin lluvia y sin atasco es igual a 0 punto 3",
        ),
        ("P(datos así de extremos | H0)", "es", "P de datos así de extremos dado H 0"),
        ("sin(x)", "es", "el seno de x"),
        ("5,080 / 8,000 = 0,635", "es", "5080 entre 8000 es igual a 0 punto 635"),
    ],
)
def test_a_sign_meant_another_way_is_left_as_it_was(text: str, lang: str, said: str) -> None:
    """Rule: what looks like the signs of statistics and is not: the variable x after an
    integral's limits, a product of fractions (no size), the Spanish word "sin", and commas
    of thousands beside a decimal one. Each was read wrong while the signs were added."""
    assert say(text, lang).text == said


def test_a_probability_in_prose_keeps_its_condition_whole() -> None:
    """Rule: "P(y = 1 | group) equal across" lost its bar, being cut into words."""
    said = say_prose("is P(y = 1 | group) equal across", "en")[0]
    assert "given group" in said and ")" not in said
    kept = "is (charges - contractual adjustments) x 100"
    assert say_prose(kept, "en")[0] == kept


@pytest.mark.parametrize(
    ("text", "en", "es"),
    [
        (
            "about 4.1e14 here",
            "about 4.1 times 10 to the power 14 here",
            "about 4 punto 1 por 10 elevado a 14 here",
        ),
        (
            "a step of 1e-6.",
            "a step of 10 to the power minus 6.",
            "a step of 10 elevado a menos 6.",
        ),
        (
            "(error 3.70e-5) so",
            "(error 3.70 times 10 to the power minus 5) so",
            "(error 3 punto 70 por 10 elevado a menos 5) so",
        ),
        ("the part 2e, or 0x1e5", "the part 2e, or 0x1e5", "the part 2e, or 0x1e5"),
    ],
)
def test_scientific_notation_is_read_alone_in_prose(text: str, en: str, es: str) -> None:
    """Rule: "4.1e14" with no operator beside it was left to the voice as written. Control: a
    label that ends in e, and a hexadecimal, are not numbers of that kind."""
    assert say_prose(text, "en")[0] == en
    assert say_prose(text, "es")[0] == es


def test_scientific_notation_with_a_decimal_comma() -> None:
    """Rule: "4,1e14" is one number in Spanish; it was said "4, 1 por 10 elevado a 14"."""
    assert say("4,1e14", "es").text == "4 punto 1 por 10 elevado a 14"
    assert say("f(4,1e5)", "es").text == "f de 4, 10 elevado a 5"
