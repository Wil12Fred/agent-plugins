"""A book's sections narrated by a model, checked by script: ``bookkit narrate``.

The worker ``book-narrator`` (``workers/book-narrator/``) writes a batch of sections at a
time, as its input schema says: each section's text in the narration's language, the book's
own text when that is a translation, what the player reads today, the word range and the
exercise count; the book's guides go whole with each request, so the house style is the
content repository's. :func:`check` holds each entry to what a script can measure, and the
retries (:mod:`bookkit.workers`) send only the sections that failed, with their problems and
last entry; one that still fails after the third attempt is written as it came, and listed.
:func:`write` puts each entry into ``narration/<lang>/<chapter>`` (:mod:`bookkit.narration`):
its heading with the book's anchor, the stamp, its paragraphs and, when the section has
exercises, its lead-in and ``[[exercises]]``; an entry that exists is replaced in place, a
new one goes in book order.

What :func:`check` blocks on, each measured with certainty: a sentence over about 200
characters; the word range (:func:`word_range`, :mod:`bookkit.narration_check`'s failing
limits); what a narration file may not hold (spans as in prose, a comment, a mark, a line
break, Markdown or a formula sign, IPA); a reference to the page; every example of the
section copied whole; the section's label said; a list in one span; a summary the section
lacks; the book's Wrong/Right labels read out; a paragraph ending on a colon; an exercises
lead-in missing. :func:`warnings` are heuristics, reported and never blocking.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
import threading
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opscore import jsonschema

from bookkit import narration, narration_check, spoken, workers
from bookkit.book import Book, Node, fenced_lines, lang_span_problems

WORKER = "book-narrator"
FORMAT = "book-narrator.request/1"
DEFAULT_MODEL = "claude:opus"
"""The worker's own default (its ``profile.toml``)."""
BATCH_CHARS = 60_000
"""A batch's sections, their text, original and reading together, stay under this."""
SENTENCE_MAX = 200

SPAN = re.compile(r'<span lang="([^"]+)"( class="mention")?>([^<]*)</span>')
ANY_SPAN = re.compile(r"<span\b[^>]*>[^<]*</span>")
ITALIC = re.compile(r"(?<![\w*])\*([^*\n]+?)\*(?![\w*])")
EXERCISE_FENCE = re.compile(r"^```exercise\n.*?^```[ \t]*\n?", re.S | re.M)
SIGNS = set("*_`$#|=^\\{}<>~[]") | set("∑∫√∞≤≥≠≈∈∉⊆⊂∪∩∀∃→←↔⇒⌊⌋⌈⌉±×÷·∂∇")
IPA_ONLY = set(
    "ɐɑɒæɓʙβɔɕçɗɖðʤəɘɚɛɜɝɞɟʄɡɠɢʛɦɧħɥʜɨɪʝɭɬɫɮʟɱɯɰŋɳɲɴøɵɸθœɶʘɹɺɾɻʀʁɽʂʃʈʧʉʊʋⱱʌɣɤʍχʎʏʑʐʒʔʡʕʢˈˌːˑ"
)
EXAMPLE_FIELDS = ("examples", "wrong", "right")

# What a narration says in its own words, by its language: small tables, English for any other.
POINTING = {
    "en": r"as you can see|as shown (below|above)|in the (table|figure|list|box|code) "
    r"(below|above)|see (figure|table|section)",
    "es": r"como (puedes ver|se puede ver|se ve|ves)|en la (tabla|figura|lista) "
    r"(de abajo|de arriba|siguiente|anterior)|ver (la )?(figura|tabla|sección)",
}
SUMMARY = {
    "en": r"In short|To sum up|In summary",
    "es": r"En resumen|En suma|Para resumir",
}
LABELS = {
    "en": r"Wrong|Right|Correct|Incorrect",
    "es": r"Incorrecto|Correcto|Mal|Bien",
}
FOR_EXAMPLE = {"en": "For example", "es": "Por ejemplo"}
ANOTHER_EXAMPLE = {"en": "Another example:", "es": "Otro ejemplo:"}
LINKS = {
    "en": r"in English,|has the answer|and|or|that|with|as|between|of|in|to|not|but",
    "es": r"en inglés,|tiene la respuesta|y|o|que|con|como|entre|de|en|a|no|sino",
}
WORD_NOUNS = {
    "en": r"word|pronoun|verb|article",
    "es": r"palabra|pronombre|verbo|art[ií]culo",
}
STRAY_WORDS = {
    "es": r"I|she|him|we|us|they|them|it|The|She|He|It|We",
}
"""Words of another language a narration in this one may leave unmarked by mistake."""


def _table(table: dict[str, str], lang: str) -> str:
    return table.get(lang, table["en"])


def plain(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text)


def norm(text: str) -> str:
    return re.sub(r"[^\w']+", " ", text).strip().lower()


def spoken_words(text: str) -> int:
    """The words a voice says of a narration's text, as :class:`narration.Entry` counts them."""
    return len(narration.TAG.sub("", text).split())


def is_sentence(text: str) -> bool:
    text = text.strip()
    return (
        " " in text
        and text[-1:] in ".?!"
        and text[:1].isupper()
        and "..." not in text
        and "…" not in text
        and not re.fullmatch(r"[\d:.]+\s*[ap]\.m\.", text)
    )


def word_range(source: int) -> tuple[int, int]:
    """The words an entry may have for a reading of ``source`` words: what
    :func:`narration_check.length_problem` does not fail."""
    low, high = narration_check.FAIL
    if source <= 0:
        return 0, narration_check.SHORT
    most = math.floor(source * high)
    if source < narration_check.SHORT:
        most = max(most, source + narration_check.SHORT)
    return math.ceil(source * low), most


def without_exercises(text: str) -> str:
    """A section's Markdown without its exercise blocks: they are not narrated, only counted."""
    return EXERCISE_FENCE.sub("", text).strip()


def _walk(value: Any, found: list[str]) -> None:
    if isinstance(value, dict):
        for key, one in value.items():
            if key in EXAMPLE_FIELDS:
                for item in one if isinstance(one, list) else [one]:
                    if isinstance(item, str):
                        found.append(plain(item).strip())
            else:
                _walk(one, found)
    elif isinstance(value, list):
        for one in value:
            _walk(one, found)


def examples(text: str, blocks: Iterable[dict[str, Any]] = (), lang: str = "") -> list[str]:
    """A section's examples: its typed blocks' ``examples``, ``wrong`` and ``right``, and whole
    sentences marked in its body (in a span of another language than ``lang``, or in
    emphasis), never in a heading, never a template ("I'm a..."), each once (variants that
    differ only in punctuation count as one, the first kept)."""
    found: list[str] = []
    for data in blocks:
        _walk(data, found)
    for line, fenced in fenced_lines(text.replace('\\"', '"')):
        if fenced or line.lstrip().startswith("#"):
            continue
        for m in SPAN.finditer(line):
            if m.group(1).split("-")[0] != lang:
                found.append(plain(m.group(3)).strip())
        for m in ITALIC.finditer(line):
            found.append(m.group(1).strip())
    out: list[str] = []
    seen: set[str] = set()
    for one in found:
        if is_sentence(one) and norm(one) not in seen:
            seen.add(norm(one))
            out.append(one)
    return out


def source_units(text: str) -> set[str]:
    """Everything the book marks as one unit (a span, an emphasis, a quoted string), normalized."""
    text = text.replace('\\"', '"')
    units = {norm(plain(m.group(3))) for m in SPAN.finditer(text)}
    units |= {norm(m.group(1)) for m in ITALIC.finditer(text)}
    units |= {norm(plain(x)) for x in re.findall(r'"([^"\\]{1,200})"', text)}
    return units


def _spans(body: str) -> list[str]:
    return [plain(m.group(3)).strip() for m in SPAN.finditer(body)]


def _present(example: str, body: str, marked: bool) -> bool:
    """The example appears whole, in a span when ``marked`` (in the body when not), or, a
    question and its answer, each part does."""
    if marked:
        spans = [norm(one) for one in _spans(body)]
        inside: Callable[[str], bool] = lambda one: norm(one) in spans  # noqa: E731
    else:
        said = f" {norm(plain(body))} "
        inside = lambda one: f" {norm(one)} " in said  # noqa: E731
    if inside(example):
        return True
    parts = [x for x in re.split(r"\s+-\s+|(?<=[?!.]),?\s+(?=[A-Z])", example) if x.strip()]
    return len(parts) > 1 and all(inside(one) for one in parts)


# -- the sections ---------------------------------------------------------------------------


def _folder(book: Book, lang: str) -> Path:
    return book.path if lang == book.meta.language else book.path / book.translation_folders[lang]


MAX_LEVEL = 4
"""The deepest heading a narration entry has (``narration.HEADING``); a deeper section is read
with its parent's."""


def sections(
    book: Book, lang: str, chapters: Iterable[str], only: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """The sections of ``chapters`` (or only the locators ``only``) in book order, as the
    request sends them, with what the checks and the writing need under ``_`` keys."""
    text = book.text if lang == book.meta.language else book.translations[lang]
    own = book.meta.language
    nodes = text.locators
    originals = book.text.locators if lang != own else {}
    wanted = set(only)
    chapter_of = {c.file: c for c in text.chapters}
    out: list[dict[str, Any]] = []
    for file in chapters:
        chapter = chapter_of[file]
        for item in spoken.narration_sources(book, lang, file):
            if wanted and item.locator not in wanted:
                continue
            if item.level > MAX_LEVEL:
                continue  # a narration entry's heading goes to level 4: its parent's entry reads it
            node = nodes.get(item.locator)
            if node is None:
                continue
            body = without_exercises(node.text)
            blocks = [
                b.data
                for b in text.blocks
                if b.locator == item.locator and b.kind != narration.EXERCISE
            ]
            original = originals.get(item.locator)
            low, high = word_range(item.words)
            out.append(
                {
                    "locator": item.locator,
                    "chapter": {
                        "file": file,
                        "number": str(chapter.number),
                        "title": chapter.title,
                    },
                    "parents": _parents(node, nodes),
                    "title": node.heading.strip() or chapter.title,
                    "word_range": {"min": low, "max": high},
                    "exercises": len(item.exercises),
                    "text": body,
                    "original": without_exercises(original.text) if original else None,
                    "reading": spoken.html_marks(item.marked),
                    "_level": item.level,
                    "_anchor": node.anchor,
                    "_source": item.source,
                    "_words": item.words,
                    "_examples": examples(body, blocks, lang),
                    "_marked": lang != own,
                    "_units": sorted(source_units(body)),
                    "_lang": lang,
                }
            )
    return out


def _parents(node: Node, nodes: dict[str, Node]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    up = nodes.get(node.parent) if node.parent else None
    while up is not None and up.depth > 1:
        found.insert(0, {"locator": up.locator, "title": up.heading.strip()})
        up = nodes.get(up.parent) if up.parent else None
    return found


def todo(
    book: Book, lang: str, found: list[dict[str, Any]], redo: bool = False
) -> list[dict[str, Any]]:
    """The sections of ``found`` to narrate: every one with ``redo``; else those without an
    entry, or with a stale one."""
    if redo:
        return found
    told: dict[str, narration.Narration] = {}
    out = []
    for one in found:
        file = one["chapter"]["file"]
        if file not in told:
            told[file] = narration.read(narration.path(book.path, lang, file))
        entry = told[file].entries.get(one["_anchor"])
        if entry is None or entry.source != one["_source"]:
            out.append(one)
    return out


def groups(found: list[dict[str, Any]], size: int) -> Iterator[list[dict[str, Any]]]:
    """Batches in book order, one chapter each, at most ``size`` sections and about
    :data:`BATCH_CHARS` characters."""
    group: list[dict[str, Any]] = []
    chars = 0
    for one in found:
        n = len(one["text"]) + len(one["original"] or "") + len(one["reading"])
        if group and (
            len(group) >= size
            or chars + n > BATCH_CHARS
            or group[-1]["chapter"]["file"] != one["chapter"]["file"]
        ):
            yield group
            group, chars = [], 0
        group.append(one)
        chars += n
    if group:
        yield group


# -- an entry -------------------------------------------------------------------------------


def clean(entry: Any) -> dict[str, Any] | None:
    """An answer's entry in the schema's shape, or None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("title"), str):
        return None
    paragraphs = entry.get("paragraphs")
    if not isinstance(paragraphs, list) or not paragraphs:
        return None
    kept = []
    for one in paragraphs:
        said = one.get("sentences") if isinstance(one, dict) else None
        if not isinstance(said, list) or not said or not all(isinstance(s, str) for s in said):
            return None
        kept.append({"sentences": [s.strip() for s in said]})
    lead = entry.get("exercises_lead_in")
    notes = entry.get("notes")
    return {
        "locator": str(entry.get("locator", "")),
        "title": entry["title"].strip(),
        "paragraphs": kept,
        "exercises_lead_in": lead.strip() if isinstance(lead, str) and lead.strip() else None,
        "notes": notes if isinstance(notes, str) else None,
    }


def _texts(section: dict[str, Any], entry: dict[str, Any]) -> list[str]:
    """What is written of ``entry``: its title, paragraphs and lead-in, each on one line."""
    out = [entry["title"]] + [" ".join(p["sentences"]) for p in entry["paragraphs"]]
    if section["exercises"] and entry["exercises_lead_in"]:
        out.append(entry["exercises_lead_in"])
    return out


def render(section: dict[str, Any], entry: dict[str, Any]) -> str:
    """The entry as the narration file holds it."""
    level: int = section["_level"]
    head = "#" * level + f' <a id="{section["_anchor"]}"></a>{entry["title"]}'
    stamp = f"<!-- source: {section['_source']} words: {section['_words']} -->"
    paragraphs = _texts(section, entry)[1:]
    if section["exercises"]:
        paragraphs.append(narration.ALL)
    return head + "\n" + stamp + "\n\n" + "\n\n".join(paragraphs) + "\n"


def _text_problems(text: str, lang: str) -> list[str]:
    """What a title or paragraph may not hold: what the narration file would read wrong."""
    out = list(dict.fromkeys(lang_span_problems(text)))
    if "\n" in text:
        out.append("a line break inside a sentence (each paragraph is one line)")
    if "<!--" in text:
        out.append("a comment would be read aloud")
    if "[[" in text:
        out.append("an exercise mark inside the text (the caller places it)")
    bare = re.sub(r"</?span\b[^>]*>", " ", text)
    signs = sorted({c for c in bare if c in SIGNS})
    if signs:
        out.append(f"Markdown or a formula sign: {' '.join(signs)} (say it in words)")
    ipa = sorted({c for c in bare if c in IPA_ONLY})
    if ipa:
        out.append(f"IPA: {' '.join(ipa)} (describe the sound and give a word that has it)")
    pointing = re.search(rf"\b({_table(POINTING, lang)})\b", bare, re.IGNORECASE)
    if pointing:
        out.append(f"points at the page: {pointing.group(0)!r} (say what it shows)")
    return out


def _label_words(lang: str) -> str:
    labels = spoken.LABELS.get(lang, spoken.LABELS["en"])
    words = {labels[key].split()[0] for key in ("chapter", "section")}
    words |= {"Section", "Chapter"}
    return "|".join(sorted(re.escape(w) for w in words))


def check(section: dict[str, Any], entry: dict[str, Any]) -> list[str]:
    """Everything wrong with ``entry`` as the narration of ``section``; none: it passes."""
    lang = section["_lang"]
    problems: list[str] = []
    if not entry["title"]:
        problems.append("the title is empty")
    sentences = [s for p in entry["paragraphs"] for s in p["sentences"]]
    for one in sentences:
        if len(plain(one)) > SENTENCE_MAX:
            problems.append(
                f"sentence of {len(plain(one))} characters (at most about {SENTENCE_MAX})"
            )
        if not one:
            problems.append("an empty sentence")
    texts = _texts(section, entry)
    for text in texts:
        problems += [p for p in _text_problems(text, lang) if p not in problems]
    words = sum(spoken_words(text) for text in texts)
    low, high = section["word_range"]["min"], section["word_range"]["max"]
    if not low <= words <= high:
        problems.append(f"{words} words, outside {low}-{high}")
    paragraphs = texts[1 : 1 + len(entry["paragraphs"])]
    body = " ".join(paragraphs)
    for example in section["_examples"]:
        if not _present(example, body, section["_marked"]):
            how = "changed or not marked" if section["_marked"] else "or changed"
            problems.append(f"example missing, {how}: {example!r}")
    outside = ANY_SPAN.sub(" ‹› ", body)  # the narration's own words, not what it quotes
    if re.match(rf"\s*({_label_words(lang)}) \d", outside):
        problems.append("starts with the section's label and number, which the player already says")
    for paragraph in paragraphs:
        if paragraph.rstrip().endswith(":"):
            problems.append("a paragraph ends on a colon, with nothing after it")
    units = set(section["_units"])
    for inner in _spans(body):
        if norm(inner) in units:
            continue  # the book writes it as one unit ("Yes, sure"): kept as it is
        items = [x.strip() for x in inner.split(",")]
        if (
            len(items) > 1
            and inner[-1:] not in ".?!"
            and "..." not in inner
            and "…" not in inner
            and all(1 <= len(x.split()) <= 3 for x in items)
        ):
            problems.append(f"a list in one span: {inner!r} (one span per item, commas outside)")
    if re.search(rf"\b({_table(SUMMARY, lang)})\b", outside):
        problems.append("adds a summary the section does not have")
    if re.search(rf"\b({_table(LABELS, lang)})\s*(,[^:]*)?:", outside):
        problems.append("reads the book's Wrong/Right labels instead of saying them as a sentence")
    if section["exercises"] and not entry["exercises_lead_in"]:
        problems.append("the section has exercises: end with one sentence that leads into them")
    return problems


def warnings(section: dict[str, Any], entry: dict[str, Any]) -> list[str]:
    """Heuristics: reported, never blocking."""
    lang = section["_lang"]
    out: list[str] = []
    paragraphs = [" ".join(p["sentences"]) for p in entry["paragraphs"]]
    body = " ".join(paragraphs)
    links = _table(LINKS, lang)
    for m in SPAN.finditer(body):
        inner, before = plain(m.group(3)).strip(), body[: m.start()].rstrip()
        inside = re.search(rf"(,\s*)?({links})\s*$", before)
        if (
            is_sentence(inner)
            and before
            and not before.endswith((":", "</span>", ".", "?", "!"))
            and not inside
        ):
            out.append(f"no colon before the sentence {inner[:40]!r}")
        if (
            not m.group(2)
            and re.search(rf"({_table(WORD_NOUNS, lang)})\s*$", before)
            and " " not in inner
        ):
            out.append(f"{inner!r} is talked about as a word but not marked as a mention")
    opener = _table(FOR_EXAMPLE, lang)
    for paragraph in paragraphs:
        intros = [
            re.sub(r"^.*</span>\s*", "", one).strip()
            for one in re.findall(r"([^.:!?]{6,}:)\s*<span", paragraph)
        ]
        for intro in sorted(set(intros)):
            if intros.count(intro) > 1 and intro.startswith(opener):
                out.append(
                    f"repeats {intro!r} in one paragraph (use {_table(ANOTHER_EXAMPLE, lang)!r})"
                )
    clean_text = ANY_SPAN.sub("", body)
    for other, run in spoken.other_language(clean_text, lang):
        out.append(f"looks {other} and is not marked: {run[:40]!r}")
    stray = STRAY_WORDS.get(lang)
    if stray:
        for word in sorted(set(re.findall(rf"\b({stray})\b", clean_text))):
            out.append(f"a word of another language not marked: {word!r}")
    return out


# -- writing --------------------------------------------------------------------------------


def write(book: Book, lang: str, section: dict[str, Any], text: str) -> Path:
    """Put one entry into its chapter's narration file: in place of the entry of its anchor,
    else before the first entry that comes after it in the book, else at the end. Under a
    lock on the file: several processes may write the same one."""
    file = section["chapter"]["file"]
    target = narration.path(book.path, lang, file)
    target.parent.mkdir(parents=True, exist_ok=True)
    order = list(narration.sources((_folder(book, lang) / file).read_text(encoding="utf-8")))
    rank = {anchor: k for k, anchor in enumerate(order)}
    mine = rank.get(section["_anchor"], len(order))
    # Several processes write the same file: a lock kept with the runs' state (never beside the
    # content), and the new file written whole, then put in place, so that a run killed while
    # writing leaves the file as it was.
    locks = workers.STATE / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9]+", "-", str(target.resolve())).strip("-")
    with open(locks / f"{name}.lock", "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        lines = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
        heads = [
            (k, m.group(2)) for k, line in enumerate(lines) if (m := narration.HEADING.match(line))
        ]
        new = text.rstrip("\n").split("\n")
        at = next((k for k, (_, anchor) in enumerate(heads) if anchor == section["_anchor"]), None)
        if at is not None:
            start = heads[at][0]
            end = heads[at + 1][0] if at + 1 < len(heads) else len(lines)
            while end > start and not lines[end - 1].strip():
                end -= 1
            lines[start:end] = new
        else:
            after = next((k for k, anchor in heads if rank.get(anchor, len(order)) > mine), None)
            if after is None:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += ([""] if lines else []) + new
            else:
                lines[after:after] = [*new, ""]
        scratch = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        scratch.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
        scratch.replace(target)
    return target


# -- the run --------------------------------------------------------------------------------


def input_schema(worker: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(
        (worker / f"{WORKER}.input.schema.json").read_text(encoding="utf-8")
    )
    return found


PUBLIC = (
    "locator",
    "chapter",
    "parents",
    "title",
    "word_range",
    "exercises",
    "text",
    "original",
    "reading",
)


def request(
    base: dict[str, Any], pending: list[dict[str, Any]], schema: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The request for ``pending``, each with its attempt, problems and last entry as written;
    checked against the worker's input schema when it is given (``ValueError``)."""
    sent = []
    for one in pending:
        last = one.get("previous")
        sent.append(
            {
                **{key: one[key] for key in PUBLIC},
                "attempt": one.get("attempt", 1),
                "problems": list(one.get("problems") or []),
                "previous": render(one, last) if isinstance(last, dict) else None,
            }
        )
    found = {**base, "sections": sent}
    if schema is not None:
        wrong = jsonschema.validate(found, schema)
        if wrong:
            raise ValueError("the request breaks the worker's input schema: " + "; ".join(wrong))
    return found


@dataclass
class Result:
    """What became of one section."""

    locator: str
    attempts: int
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    written: bool = False

    @property
    def status(self) -> str:
        if not self.written:
            return "not written"
        if self.problems:
            return "written with problems"
        return "passed" if self.attempts == 1 else f"passed on attempt {self.attempts}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "status": self.status,
            "attempts": self.attempts,
            "written": self.written,
            "problems": self.problems,
            "warnings": self.warnings,
        }


def state_for(book: Book, lang: str) -> Path:
    name = re.sub(r"[^A-Za-z0-9]+", "-", str(book.path.resolve())).strip("-")
    return workers.STATE / f"book-{name}-{lang}"


def narrate(
    book: Book,
    lang: str,
    found: list[dict[str, Any]],
    model: workers.Model,
    guides: Iterable[Path],
    *,
    batch: int = 10,
    parallel: int = 3,
    until: Any = None,
    worker: Path | None = None,
    state: Path | None = None,
    log: Callable[[str], None] = print,
) -> list[Result]:
    """Narrate the sections ``found`` (from :func:`sections`) into the book's narration files,
    ``parallel`` batches at once."""
    folder = workers.worker_dir(WORKER, worker)
    schema = input_schema(folder)
    base = {
        "format": FORMAT,
        "book": {"id": book.meta.id, "title": book.meta.title},
        "lang": lang,
        "book_lang": book.meta.language,
        "guides": [{"name": one.name, "text": one.read_text(encoding="utf-8")} for one in guides],
    }
    batches = list(groups(found, batch))
    for one in batches:
        request(base, one, schema)  # a bad request fails here, before any model is asked
    by_key = {_key(one): one for one in found}
    by_locator = {one["locator"]: one for one in found}
    noted: dict[str, list[str]] = {}
    lock = threading.Lock()

    def entries(answer: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for raw in answer.get("entries") or []:
            entry = clean(raw)
            if entry is not None and entry["locator"] in by_locator:
                out[_key(by_locator[entry["locator"]])] = entry
        return out

    def keep(section: dict[str, Any], entry: dict[str, Any]) -> None:
        write(book, lang, section, render(section, entry))
        with lock:
            noted[section["locator"]] = warnings(section, entry)

    job = workers.Job(
        worker=folder,
        model=model,
        key=_key,
        request=lambda pending: request(base, pending, schema),
        entries=entries,
        check=check,
        write=keep,
        state=state or state_for(book, lang),
        log=log,
        keep_failed=True,
    )
    outcomes = workers.run(job, batches, workers=parallel, until=until, name="book")
    order = {_key(one): k for k, one in enumerate(found)}
    results = []
    for done in sorted(outcomes, key=lambda o: order.get(o.key, len(order))):
        locator = by_key[done.key]["locator"] if done.key in by_key else done.key
        results.append(
            Result(locator, done.attempts, done.problems, noted.get(locator, []), done.written)
        )
    return results


def _key(section: dict[str, Any]) -> str:
    """A section's key, for its claim and its entry: its locator and its source, so that a
    section changed since an earlier run is taken again."""
    return f"{section['locator']}@{section['_source']}"
