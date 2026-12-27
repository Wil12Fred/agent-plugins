"""Text read in another language than its section's: ``<span lang>`` and ``[spoken] lang``.

An English course may teach in Spanish and keep its examples in English: the spoken text
reads each run in its own language (its formulas and labels too) and marks it, so an
audiobook gives that run to the voice of its language. The EPUB gives it a real ``lang``.
Each rule is refused on a mutation of the good fixture book, beside its control."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import edit

from bookkit import epub, spoken
from bookkit.book import read
from bookkit.rules import check

N1 = "01-numbers.md"
ES1 = "translations/es/01-numbers.md"
EN_LINE = "A digit's value depends on its place: in `352` the `5` stands for fifty."
ES_LINE = "El valor de una cifra depende de su posición: en `352` el `5` vale cincuenta."
SAID_EN = 'A digit is <span lang="es">una cifra</span> in Spanish.'
SAID_ES = 'Una cifra es <span lang="en">a digit</span> en inglés.'


def rules(book: Path) -> list[str]:
    return sorted(p.rule for p in check(read(book)).problems)


def messages(book: Path) -> str:
    return "\n".join(p.message for p in check(read(book)).problems)


def with_spans(book: Path) -> Path:
    """A Spanish run in the book's section 1.1, an English one in the translation's: each
    keeps the other's language, as a translation keeps its examples."""
    edit(book / N1, EN_LINE, f"{EN_LINE}\n{SAID_EN}")
    edit(book / ES1, ES_LINE, f"{ES_LINE}\n{SAID_ES.replace('en inglés', 'en inglés')}")
    return book


def pairs(found: list[spoken.Segment]) -> list[tuple[str, str]]:
    return [(s.lang, s.text) for s in found]


def chapter(book: Path, lang: str | None = None) -> spoken.SpokenChapter:
    return spoken.speak(read(book), lang).chapters[0]


# --- spans --------------------------------------------------------------------------------


def test_a_span_is_read_in_its_language_and_marked(copy_book: Callable[[str], Path]) -> None:
    """Control for the span rules below: the run is in the text a voice reads, without
    marks, and in the marked text as a segment of its own language."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f"{EN_LINE}\n{SAID_EN}")
    edit(book / ES1, ES_LINE, f'{ES_LINE}\nUn dígito es <span lang="es">una cifra</span>.')
    assert rules(book) == []
    said = chapter(book)
    assert "A digit is una cifra in Spanish." in said.text
    assert spoken.OPEN not in said.text and spoken.CLOSE not in said.text
    parts = pairs(spoken.segments(said.marked, "en"))
    assert ("es", "una cifra") in parts
    assert parts[parts.index(("es", "una cifra")) + 1][1].startswith("in Spanish.")


def test_the_epub_gives_a_span_its_language(copy_book: Callable[[str], Path]) -> None:
    book = with_spans(copy_book("good"))
    built = epub.build(read(book), book.parent / "dist")
    assert built.problems == []
    with zipfile.ZipFile(built.epub) as z:
        page = z.read("OEBPS/01-numbers.xhtml").decode()
    assert '<span lang="es" xml:lang="es">una cifra</span>' in page


def test_a_formula_in_a_span_is_said_in_the_span_s_language(
    copy_book: Callable[[str], Path],
) -> None:
    """A code span inside an English run in Spanish text is read in English: a voice for
    English must not say Spanish words."""
    book = copy_book("good")
    edit(book / ES1, ES_LINE, f'{ES_LINE}\n<span lang="en">It runs in `O(n)` time</span>.')
    edit(book / N1, EN_LINE, f'{EN_LINE}\n<span lang="en">It runs in `O(n)` time</span>.')
    parts = dict(pairs(spoken.segments(chapter(book, "es").marked, "es")))
    assert "big O of n" in parts["en"]


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ('<span lang="english">a digit</span>', "'english' is not a language tag"),
        ('<span lang="en">a digit', "a span other than <span lang="),
        ('<span lang="en">a <span lang="es">b</span></span>', "a span inside another"),
        ('<span class="x">a digit</span>', "a span other than <span lang="),
    ],
)
def test_a_span_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], line: str, said: str
) -> None:
    """``lang-span``: a span that names no language, is not closed on its line or holds
    another would read the wrong words in the wrong voice."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f"{EN_LINE}\n{line}")
    assert "lang-span" in rules(book)
    assert said in messages(book)


def test_a_span_in_code_is_code(copy_book: Callable[[str], Path]) -> None:
    """Control: a span written in a code span, to show how to write one, is not checked."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f'{EN_LINE}\nWrite `<span lang="en">` to mark English.')
    edit(book / ES1, ES_LINE, f'{ES_LINE}\nEscribe `<span lang="en">` para marcar inglés.')
    assert rules(book) == []


def test_a_translation_keeps_the_book_s_spans(copy_book: Callable[[str], Path]) -> None:
    """``translation``: a translation that loses a span reads the book's other-language run
    in its own language: the English examples of a Spanish-taught course, said in Spanish."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f"{EN_LINE}\n{SAID_EN}")
    edit(book / ES1, ES_LINE, f"{ES_LINE}\nUn dígito es una cifra.")
    assert "language spans of the book missing: es" in messages(book)


def test_a_block_s_text_field_is_checked_and_translated_with_its_spans(
    copy_book: Callable[[str], Path],
) -> None:
    """``lang-span`` and ``translation`` in a typed block's text, as in prose."""
    book = copy_book("good")
    old = "solution: Multiplication first, 3 x 4 = 12, then 2 + 12 = 14."
    edit(book / N1, old, old.replace("Multiplication first", '<span lang="es">Primero</span>'))
    assert "solution: language spans of the book missing: es" in messages(book)
    edit(book / N1, '<span lang="es">', '<span lang="spanish">')
    assert "lang-span" in rules(book)


# --- a kind read in one language --------------------------------------------------------


def test_a_kind_the_book_reads_in_english_is_english_in_the_translation(
    copy_book: Callable[[str], Path],
) -> None:
    """``[spoken] lang``: the example's fields are read in English in the Spanish text, its
    label (*Ejemplo.*) in Spanish; a span marks a run back in Spanish."""
    book = copy_book("good")
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write('\n[spoken]\nlang = { example = "en" }\n')
    edit(
        book / ES1,
        "solution: Primero la multiplicación",
        'solution: <span lang="es">Primero la multiplicación</span>',
    )
    edit(
        book / N1,
        "solution: Multiplication first",
        'solution: <span lang="es">Primero la multiplicación</span>',
    )
    assert rules(book) == []
    parts = pairs(spoken.segments(chapter(book, "es").marked, "es"))
    assert ("en", "Calcula 2 plus 3 times 4.") in parts  # its formula in English too
    ejemplo = next(k for k, (_, text) in enumerate(parts) if text.endswith("Ejemplo."))
    assert parts[ejemplo][0] == "es" and parts[ejemplo + 1][0] == "en"
    assert ("es", "Solución. Primero la multiplicación,") in parts


def untranslated(book: Path) -> Path:
    """The Spanish translation leaves the heading of 1.1.1 and its exercise's prompt, first
    option and hint as the book has them: an English course keeps its examples."""
    edit(book / "translations/es/01-numbers.md", "1.1.1 Leer numerales", "1.1.1 Reading numerals")
    edit(
        book / "translations/es/01-numbers.md",
        "prompt: ¿Qué vale la cifra `5` en `352`?",
        "prompt: |\n  What does the digit `5` stand for in `352`?",
    )
    edit(
        book / "translations/es/01-numbers.md",
        "Cuenta las posiciones desde la derecha.",
        "Count the places from the right.",
    )
    return book


def test_text_a_translation_leaves_as_the_book_s_is_read_in_the_book_s_language(
    copy_book: Callable[[str], Path],
) -> None:
    """``[spoken] untranslated = true``: a heading's title, a block's field or an option the
    Spanish translation left exactly as the English book has them is English, read in
    English; the labels (*Ejercicio*, *Pista*) and what it did translate stay Spanish."""
    book = untranslated(copy_book("good"))
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write("\n[spoken]\nuntranslated = true\n")
    assert rules(book) == []
    parts = pairs(spoken.segments(chapter(book, "es").marked, "es"))
    assert ("en", "Reading numerals.") in parts  # its period too: no segment of its own
    assert ("en", "What does the digit 5 stand for in 352?") in parts
    assert ("en", "Count the places from the right.") in parts
    pista = next(k for k, (_, text) in enumerate(parts) if text.endswith("Pista:"))
    assert parts[pista][0] == "es" and parts[pista + 1][0] == "en"
    assert not any(lang == "en" and "multiplicación" in text for lang, text in parts)
    assert [lang for lang, _ in pairs(spoken.segments(chapter(book).marked, "en"))] == ["en"] * len(
        spoken.segments(chapter(book).marked, "en")
    )  # the book itself is unchanged


ENTITY = """
```entity
id: digit
type: word
name: "digit"
text: "{text}"
attrs: {{"examples": ["The digit 5 stands for fifty."], "register": "neutral"}}
source: ["https://example.org/digits"]
checked: 2026-12-24
```
"""


def test_an_entity_s_name_and_attributes_left_as_the_book_s_are_read_in_its_language(
    copy_book: Callable[[str], Path],
) -> None:
    """An entity's name, aliases and attribute values left as the book has them are the
    book's text too: with ``[spoken] untranslated`` they are read in English, its translated
    text in Spanish."""
    book = copy_book("good")
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write(
            '\n[[entity_types]]\nid = "word"\ntitle = "Word"\n'
            'attrs = { "examples" = "list", "register" = "text" }\n'
            "\n[spoken]\nuntranslated = true\n"
        )
    for path, text in (
        ("01-numbers.md", "A sign for a number."),
        (ES1, "Un signo para un número."),
    ):
        with (book / path).open("a", encoding="utf-8") as chapter_file:
            chapter_file.write(ENTITY.format(text=text))
    assert rules(book) == []
    parts = pairs(spoken.segments(chapter(book, "es").marked, "es"))
    said = " ".join(text for lang, text in parts if lang == "en")
    assert "digit" in said and "The digit 5 stands for fifty" in said and "neutral" in said
    assert any(lang == "es" and "Un signo para un número" in text for lang, text in parts)


def test_a_run_in_another_language_is_read_by_that_language_s_map(
    copy_book: Callable[[str], Path],
) -> None:
    """``=`` is *significa* in the Spanish map and *means* in the English one: in an English
    run of the Spanish text it is *means*; outside it, *significa*."""
    book = copy_book("good")
    (book / "spoken").mkdir()
    (book / "spoken/en.json").write_text('{"=": "means"}', encoding="utf-8")
    (book / "spoken/es.json").write_text('{"=": "significa"}', encoding="utf-8")
    edit(
        book / ES1,
        ES_LINE,
        f'{ES_LINE}\nAsí: `a` = `b`. <span lang="en">Then `big` = `large`.</span>',
    )
    parts = pairs(spoken.segments(chapter(book, "es").marked, "es"))
    assert ("en", "Then big means large.") in parts
    assert any(lang == "es" and "Así: a significa b." in text for lang, text in parts)


def test_without_untranslated_a_translation_is_read_in_its_language(
    copy_book: Callable[[str], Path],
) -> None:
    """Control: the same translation, without the setting, is read all in Spanish."""
    book = untranslated(copy_book("good"))
    assert rules(book) == []
    parts = pairs(spoken.segments(chapter(book, "es").marked, "es"))
    assert {lang for lang, _ in parts} == {"es"}


@pytest.mark.parametrize(
    ("table", "said"),
    [
        ('untranslated = "yes"', "spoken.untranslated must be true or false"),
        ('lang = { sample = "en" }', "'sample' is not a kind of block"),
        ('lang = { example = "English" }', "'English' is not a language tag"),
        ('voice = "x"', "unknown key spoken.'voice'"),
        ('terms = ["while"]', "spoken.terms must be a table of language = list"),
        ('terms = { english = ["while"] }', "'english' is not a language tag"),
        ('terms = { en = "while" }', "spoken.terms.en must be a list of non-empty text"),
        ('terms = { en = ["while "] }', "without spaces around it"),
        ('terms = { en = ["while"], es = ["while"] }', "'while' is in both en and es"),
    ],
)
def test_a_spoken_table_out_of_shape_is_refused(
    copy_book: Callable[[str], Path], table: str, said: str
) -> None:
    book = copy_book("good")
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write(f"\n[spoken]\n{table}\n")
    assert said in messages(book)


def test_a_declared_term_is_read_in_its_language(copy_book: Callable[[str], Path]) -> None:
    """``[spoken] terms``: code words and product names inside Spanish are read in English,
    in prose and as a whole code span, only as declared; the spoken map still wins."""
    book = copy_book("good")
    line = "Escribe `node.next` o while en Toolbox, no whiles ni `prev.next`; usa merge."
    edit(book / ES1, ES_LINE, f"{ES_LINE}\n{line}")
    before = pairs(spoken.segments(chapter(book, "es").marked, "es"))
    assert {lang for lang, _ in before} == {"es"}  # control: nothing is guessed
    english = chapter(book).marked
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write('\n[spoken]\nterms = { en = ["node.next", "while", "Toolbox", "merge"] }\n')
    (book / "spoken").mkdir(exist_ok=True)
    (book / "spoken/es.json").write_text('{"merge": "fusiona"}', encoding="utf-8")
    assert rules(book) == []
    parts = pairs(spoken.segments(chapter(book, "es").marked, "es"))
    assert [t for lang, t in parts if lang == "en"] == ["node dot next", "while", "Toolbox,"]
    assert any(
        lang == "es" and "no whiles ni prev punto next; usa fusiona." in t for lang, t in parts
    )
    assert chapter(book).marked == english  # the book's own language: as before


# --- the marks ---------------------------------------------------------------------------


def test_segments_split_by_language_mention_and_paragraph() -> None:
    """A run marked back inside another is in that language; a mention is a segment of its
    own; a blank line starts a paragraph; runs of one language in one paragraph join; a run
    of only spaces is no segment."""
    o, s, c, mo, mc = spoken.OPEN, spoken.SEP, spoken.CLOSE, spoken.MOPEN, spoken.MCLOSE
    marked = (
        f"Uno {o}en{s}two {o}es{s}tres{c} four{c} cinco{o}en{s} {c} seis\n\nUsa {mo}an{mc} antes"
    )
    assert spoken.segments(marked, "es") == [
        spoken.Segment("es", "Uno"),
        spoken.Segment("en", "two"),
        spoken.Segment("es", "tres"),
        spoken.Segment("en", "four"),
        spoken.Segment("es", "cinco seis"),
        spoken.Segment("es", "Usa", paragraph=1),
        spoken.Segment("es", "an", mention=True, paragraph=1),
        spoken.Segment("es", "antes", paragraph=1),
    ]
    assert spoken.plain_text(marked) == "Uno two tres four cinco  seis\n\nUsa an antes"
    assert spoken.segments("solo texto", "es") == [spoken.Segment("es", "solo texto")]
    # a run of only punctuation ends the run before it, never a segment of its own
    assert spoken.segments(f"Sección 1: {o}en{s}Be here{c}. Usa {o}en{s}is{c}, no", "es") == [
        spoken.Segment("es", "Sección 1:"),
        spoken.Segment("en", "Be here."),
        spoken.Segment("es", "Usa"),
        spoken.Segment("en", "is,"),
        spoken.Segment("es", "no"),
    ]
    assert spoken.Segment("en", "an", True, 2).as_dict() == {
        "lang": "en",
        "text": "an",
        "paragraph": 2,
        "mention": True,
    }


# --- runs that look like another language --------------------------------------------------


def test_an_unmarked_english_run_in_spanish_is_a_warning(copy_book: Callable[[str], Path]) -> None:
    """A run that looks English in Spanish text, unmarked, is listed as ``maybe``, never as
    unsaid; marked, it is not listed; Spanish is never flagged (the control)."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f"{EN_LINE}\nShe has lived here for years.")
    edit(book / ES1, ES_LINE, f"{ES_LINE}\nPor ejemplo: She has lived here for years.")
    found = spoken.speak(read(book), "es")
    assert [(u.text, u.reading) for u in found.maybe] == [("She has lived here for years", "en")]
    assert not [u for u in found.unsaid if u.kind == "lang"]
    edit(
        book / ES1,
        "She has lived here for years.",
        '<span lang="en">She has lived here for years.</span>',
    )
    assert spoken.speak(read(book), "es").maybe == []
    assert spoken.speak(read(book), "en").maybe == []


@pytest.mark.parametrize(
    ("text", "lang", "found"),
    [
        ("Por ejemplo: She has lived here for years.", "es", ["She has lived here for years"]),
        ("El valor de una cifra depende de su posición.", "es", []),
        ("Los números de la tabla son pares.", "en", ["Los números de la tabla son pares"]),
        ("The value of a digit depends on its place.", "en", []),
        ("Hi there", "es", []),
        ("Ver: you have.", "es", []),
        ("Por ejemplo she is the best de la clase.", "es", []),
        ("She has lived here.", "fr", []),
    ],
)
def test_what_looks_like_the_other_language(text: str, lang: str, found: list[str]) -> None:
    """Two words or more only the other language uses, none of this one's, in a run of
    three words or more; a language other than English and Spanish is never guessed."""
    assert [run for _, run in spoken.other_language(text, lang)] == found


def test_a_paragraph_a_spoken_block_speaks_for_is_not_guessed(
    copy_book: Callable[[str], Path],
) -> None:
    """The words a voice reads are the spoken block's: an English run in the paragraph it
    replaces is no warning (the block may well mark it)."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f"{EN_LINE}\nShe has lived here for years.")
    edit(
        book / ES1,
        ES_LINE,
        f"{ES_LINE}\n\nPor ejemplo: She has lived here for years.\n\n"
        "```spoken\nPor ejemplo: vive aquí desde hace años.\n```\n",
    )
    assert spoken.speak(read(book), "es").maybe == []


# --- a word talked about as a word ----------------------------------------------------------


def mentions(book: Path, lang: str | None = None) -> list[tuple[str, str]]:
    return [
        (s.lang, s.text)
        for s in spoken.segments(chapter(book, lang).marked, lang or "en")
        if s.mention
    ]


def test_a_mention_is_a_segment_of_its_own(copy_book: Callable[[str], Path]) -> None:
    """``<span class="mention">``, with or without a ``lang``, is said on its own so a voice
    gives the word its strong form; the text a voice reads is unchanged around it, and the
    EPUB shows it as a mention."""
    book = copy_book("good")
    line = 'Write <span class="mention">an</span> before a vowel.'
    edit(book / N1, EN_LINE, f"{EN_LINE}\n{line}")
    edit(
        book / ES1,
        ES_LINE,
        f'{ES_LINE}\nSe escribe <span lang="en" class="mention">an</span> antes de vocal.',
    )
    assert rules(book) == []
    assert mentions(book) == [("en", "an")]
    assert mentions(book, "es") == [("en", "an")]
    assert "Write an before a vowel." in chapter(book).text
    built = epub.build(read(book), book.parent / "dist")
    with zipfile.ZipFile(built.epub) as z:
        page = z.read("OEBPS/01-numbers.xhtml").decode()
    assert '<span class="mention">an</span>' in page


def test_emphasis_is_a_mention_only_when_the_book_says_so(copy_book: Callable[[str], Path]) -> None:
    """``[spoken] mention = "emphasis"``: one emphasised word is a mention; two words, bold,
    and any emphasis in a book without the line (the control) are not."""
    book = copy_book("good")
    line = "Write *an* before a vowel, **never** _a_ there, *not this one*."
    edit(book / N1, EN_LINE, f"{EN_LINE}\n{line}")
    edit(book / ES1, ES_LINE, f"{ES_LINE}\nSe escribe *an* antes de vocal.")
    assert mentions(book) == []
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write('\n[spoken]\nmention = "emphasis"\n')
    assert rules(book) == []
    assert mentions(book) == [("en", "an"), ("en", "a")]
    assert "Write an before a vowel, never a there, not this one." in chapter(book).text


def test_a_mention_option_other_than_emphasis_is_refused(copy_book: Callable[[str], Path]) -> None:
    book = copy_book("good")
    with (book / "book.toml").open("a", encoding="utf-8") as toml:
        toml.write('\n[spoken]\nmention = "code"\n')
    assert 'spoken.mention must be "emphasis"' in messages(book)


def test_a_span_of_another_class_is_refused(copy_book: Callable[[str], Path]) -> None:
    """``lang-span``: only a language and a mention are spans the spoken text reads."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, f'{EN_LINE}\nA <span class="mention" title="x">word</span>.')
    assert "lang-span" in rules(book)


# --- spans in a spoken block ----------------------------------------------------------------

SPOKEN_ES = (
    "\n\n| Forma | Ejemplo |\n|---|---|\n| pasado | She lived here |\n\n"
    '```spoken\nEn pasado se dice <span lang="en">She lived here</span>, '
    'con <span lang="en" class="mention">lived</span>.\n```\n'
)
SPOKEN_EN = (
    "\n\n| Form | Example |\n|---|---|\n| past | She lived here |\n\n"
    "```spoken\nIn the past it is She lived here, with lived.\n```\n"
)


def test_a_spoken_block_reads_its_spans(copy_book: Callable[[str], Path]) -> None:
    """A spoken block is the words a voice says, so its English run is said in English and
    its mention on its own; what a voice reads has no markup."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, EN_LINE + SPOKEN_EN)
    edit(book / ES1, ES_LINE, ES_LINE + SPOKEN_ES)
    assert rules(book) == []
    said = chapter(book, "es")
    assert "En pasado se dice She lived here, con lived." in said.text
    assert "<span" not in said.text
    parts = spoken.segments(said.marked, "es")
    assert ("en", "She lived here,") in [(s.lang, s.text) for s in parts]
    assert [(s.lang, s.text) for s in parts if s.mention] == [("en", "lived")]


def test_a_span_in_a_spoken_block_is_held_like_one_in_prose(
    copy_book: Callable[[str], Path],
) -> None:
    """``lang-span``: in a spoken block a span is read, so one out of shape is refused
    there too; in any other code block it is code (the control)."""
    book = copy_book("good")
    edit(book / N1, EN_LINE, EN_LINE + SPOKEN_EN)
    edit(book / ES1, ES_LINE, ES_LINE + SPOKEN_ES.replace('lang="en">She', 'lang="english">She'))
    assert "lang-span" in rules(book)


def test_a_span_in_another_code_block_is_code(copy_book: Callable[[str], Path]) -> None:
    other = copy_book("good")
    code = '\n\n```text\n<span lang="english">x</span>\n```\n'
    edit(other / N1, EN_LINE, EN_LINE + code)
    edit(other / ES1, ES_LINE, ES_LINE + code)
    assert "lang-span" not in rules(other)
