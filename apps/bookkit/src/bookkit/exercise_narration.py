"""Exercises said aloud: what a voice reads to set an exercise, by a model, checked by script.

An exercise bank is a JSON list of exercises (or ``{"items": [...]}``), each with an ``id``, a
``type``, a ``prompt`` and, for a choice, ``options`` (``[{"id": "A", "text": ...}]``); an
exercise with ``media`` is seen or heard, and not said. Its spoken text is kept beside the bank
in a **spoken map**, ``spoken/<lang>.json`` (``{"<exercise id>": "words"}``), as a book's is:
the bank itself is never rewritten.

The worker ``exercise-narrator`` writes the words, a batch at a time (:mod:`bookkit.workers`);
:func:`check` holds each to what a listener needs: every word of the exercise's item said, in
order; each blank said as a blank; each option said with its letter, in order; nothing a voice
cannot say (Markdown, code marks, underscores); no answer given away; sentences a listener can
follow.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from bookkit import workers

SPEAKABLE = (
    "choice",
    "multi-choice",
    "correction",
    "transform",
    "dialogue",
    "fill-blank",
    "usage",
    "short-answer",
)
"""The types a voice can set and a spoken answer can answer (not: match, gaps, ordering...)."""
BLANK = re.compile(r"_{2,}|\{\{\s*\d+\s*\}\}|…{2,}|\.{4,}")
UNSAYABLE = re.compile(r"[`*_#|<>{}\[\]]|\\")
SENTENCE_MAX = 220
BLANK_WORD = {"en": "blank", "es": "espacio"}
OPTION_WORD = {"en": "option", "es": "opción"}
SAYING = {
    "en": frozenset(
        [
            "say",
            "says",
            "then",
            "you",
            "or",
            "and",
            "use",
            "the",
            "verb",
            "word",
            "words",
            "letter",
            "letters",
            "complete",
            "sentence",
            "choose",
            "right",
            "correct",
            "form",
            "write",
            "question",
            "mark",
            "option",
            "to",
            "hyphen",
            "dash",
            "slash",
            "plus",
            "comma",
            "apostrophe",
            "quote",
            "unquote",
        ]
    ),
    "es": frozenset(
        [
            "dice",
            "dices",
            "luego",
            "tú",
            "o",
            "y",
            "usa",
            "el",
            "la",
            "los",
            "las",
            "verbo",
            "palabra",
            "palabras",
            "letra",
            "letras",
            "completa",
            "oración",
            "frase",
            "elige",
            "correcta",
            "correcto",
            "forma",
            "escribe",
            "pregunta",
            "opción",
            "guion",
            "barra",
            "más",
            "coma",
            "apóstrofo",
            "comillas",
        ]
    ),
}
"""The words a spoken exercise may add before its options, to say who speaks, a mark, or the
instruction in spoken words; any other word not in the exercise is added."""
GIVEAWAY = {
    "en": (
        "the answer is",
        "the correct answer",
        "the right answer",
        "is correct",
        "is the correct",
    ),
    "es": ("la respuesta es", "la respuesta correcta", "es correcta", "es la correcta"),
}


def load(bank: Path) -> list[dict[str, Any]]:
    data = json.loads(bank.read_text(encoding="utf-8"))
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError(f"{bank}: not a list of exercises (nor {{'items': [...]}})")
    return [item for item in items if isinstance(item, dict) and item.get("id")]


def map_path(bank: Path, lang: str) -> Path:
    return bank.parent / "spoken" / f"{lang}.json"


def read_map(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {str(key): str(value) for key, value in data.items()}


def keep(path: Path, exercise: str, words: str) -> None:
    """Add one entry to the map, under a lock: several processes write the same map. The lock
    lives with the runs' state, never beside the content."""

    path.parent.mkdir(parents=True, exist_ok=True)
    locks = workers.STATE / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9]+", "-", str(path.resolve())).strip("-")
    with open(locks / f"{name}.lock", "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = read_map(path)
        current[exercise] = words
        scratch = path.with_suffix(f".{os.getpid()}.tmp")
        scratch.write_text(
            json.dumps(dict(sorted(current.items())), ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        scratch.replace(path)


def matches(item: dict[str, Any], where: dict[str, str]) -> bool:
    """``where``: field (or ``a|b``, any of them) = value, all of them."""

    for fields, value in where.items():
        if not any(str(item.get(one, "")) == value for one in fields.split("|")):
            return False
    return True


SCREEN_INPUT = ("tiles", "letters")
"""Answered by arranging pieces on a screen: not said."""


def speakable(item: dict[str, Any], types: Iterable[str] = SPEAKABLE) -> bool:
    """A voice can set it and a spoken answer can answer it: a type of ``types``, no picture or
    recording, nothing to arrange on a screen, no passage to read first, and not a template (a new
    sentence each time, made where it is shown)."""

    return (
        item.get("type") in set(types)
        and not item.get("media")
        and item.get("input") not in SCREEN_INPUT
        and not item.get("template")
        and not item.get("passage")
        and not item.get("passage_from")
        and bool(str(item.get("prompt") or "").strip())
    )


def options(item: dict[str, Any]) -> list[dict[str, str]]:
    found = item.get("options") or []
    return [
        {"id": str(one.get("id")), "text": str(one.get("text", ""))}
        for one in found
        if isinstance(one, dict) and one.get("id") is not None
    ]


def shown(item: dict[str, Any]) -> dict[str, Any]:
    """What the worker is sent of an exercise: never its answer."""

    sent: dict[str, Any] = {
        "id": str(item["id"]),
        "type": item.get("type"),
        "prompt": item["prompt"],
    }
    if options(item):
        sent["options"] = options(item)
    return sent


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("’", "'").replace("‘", "'")
    return re.sub(r"[^\w' ]+", " ", text)


def _words(text: str) -> list[str]:
    return [word.strip("'") for word in _plain(BLANK.sub(" ", text)).split() if word.strip("'")]


def _in_order(needed: list[str], said: list[str]) -> list[str]:
    """The words of ``needed`` not found in ``said`` in that order (as a subsequence)."""

    missing, at = [], 0
    for word in needed:
        try:
            at = said.index(word, at) + 1
        except ValueError:
            missing.append(word)
    return missing


def _answers(item: dict[str, Any]) -> list[str]:
    found = [str(one) for one in item.get("expected_answers") or []]
    found += [
        one["text"]
        for one in item.get("options") or []
        if isinstance(one, dict) and one.get("correct") is True and one.get("text")
    ]
    return found


def _item_text(prompt: str) -> str:
    """The exercise's item: what follows its instruction ("Complete the sentence: ..."), or all."""

    head, colon, rest = prompt.partition(": ")
    short = colon and "\n" not in head and len(head.split()) <= 12
    return rest if short and rest.strip() else prompt


def check(item: dict[str, Any], words: str, lang: str) -> list[str]:
    """Everything wrong with ``words`` as the spoken text of ``item``; none: it passes."""

    problems: list[str] = []
    text = words.strip()
    if not text:
        return ["the spoken text is empty"]
    marks = sorted(set(UNSAYABLE.findall(text)))
    if marks:
        problems.append(
            f"it has marks a voice cannot say: {' '.join(marks)}; say them in words or drop them"
        )
    said = _words(text)
    blank = BLANK_WORD.get(lang, "blank")
    prompt = str(item["prompt"])
    blanks = len(BLANK.findall(prompt))
    if blanks and sum(1 for word in said if word.startswith(blank)) < blanks:
        problems.append(f'the exercise has {blanks} blank(s): say each as "{blank}"')
    label = OPTION_WORD.get(lang, "option")
    # The exercise's own words come before its options: an option's words do not stand in for
    # them (a "(a / an)" said as "At or an?" would pass on "Option A: a").
    first = options(item)[0]["id"].lower() if options(item) else None
    before = said
    if first is not None:
        cut = next(
            (k for k in range(len(said) - 1) if said[k] == label and said[k + 1] == first), None
        )
        before = said[:cut] if cut is not None else said
    item_text = _item_text(prompt)
    offered = {word for one in options(item) for word in _words(one["text"])}
    for group in re.findall(r"\(([^()]*)\)", item_text):
        if offered and set(_words(group)) <= offered:
            item_text = item_text.replace(f"({group})", " ")  # it only repeats the options
    missing = _in_order(_words(item_text), before)
    exercise_words = set(_words(prompt + " " + " ".join(one["text"] for one in options(item))))
    answer_words = {word for answer in _answers(item) for word in _words(answer)}
    # A word of the answer is reported as a giveaway below, never named here.
    added = sorted(
        set(before) - exercise_words - answer_words - {blank} - SAYING.get(lang, frozenset())
    )
    if added:
        problems.append(
            "it adds words that are not in the exercise, before its options: "
            + ", ".join(added[:8])
        )
    if missing:
        problems.append(
            "these words of the exercise are not said before its options, or not in their "
            "order: " + ", ".join(missing[:8])
        )
    at = 0
    plain = " ".join(said)
    for one in options(item):
        marker = f"{label} {one['id'].lower()}"
        found = plain.find(marker, at)
        if found < 0:
            problems.append(
                f'option {one["id"]} is not said as "{label.capitalize()} {one["id"]}", in order'
            )
            continue
        at = found + len(marker)
        lost = _in_order(_words(one["text"]), plain[at:].split())
        if lost:
            problems.append(
                f"option {one['id']} is not said whole after its letter: " + ", ".join(lost[:6])
            )
    known = " ".join(_words(prompt + " " + " ".join(one["text"] for one in options(item))))
    for answer in _answers(item):
        spoken_answer = " ".join(_words(answer))
        if (
            len(spoken_answer) >= 2
            and f" {spoken_answer} " in f" {plain} "
            and f" {spoken_answer} " not in f" {known} "
        ):
            problems.append(
                "it says the answer; never say it (nor any word that answers the blank)"
            )
    lowered = text.lower()
    for phrase in GIVEAWAY.get(lang, ()):
        if phrase in lowered and phrase not in prompt.lower():
            problems.append(f'it says "{phrase}": never say which answer is right')
    for sentence in re.split(r"(?<=[.?!])\s+", text):
        if len(sentence) > SENTENCE_MAX:
            problems.append(
                f"a sentence is longer than {SENTENCE_MAX} characters: split it "
                f"({sentence[:60]}...)"
            )
    allowed = 3 * len(_words(prompt + " " + " ".join(one["text"] for one in options(item)))) + 25
    if len(said) > allowed:
        problems.append(f"it is too long ({len(said)} words): say the exercise, nothing more")
    return problems


def todo(
    bank: Path,
    lang: str,
    where: dict[str, str],
    types: Iterable[str] = SPEAKABLE,
    redo: bool = False,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """The exercises to narrate: speakable, matching ``where``, not yet in the map (unless redo)."""

    done = set() if redo else set(read_map(map_path(bank, lang)))
    chosen = [
        item
        for item in load(bank)
        if speakable(item, types) and matches(item, where) and str(item["id"]) not in done
    ]
    return chosen[:limit] if limit else chosen


def narrate(
    bank: Path,
    lang: str,
    items: list[dict[str, Any]],
    model: workers.Model,
    *,
    batch: int = 20,
    parallel: int = 4,
    until: Any = None,
    guides: Iterable[Path] = (),
    worker: Path | None = None,
    state: Path | None = None,
    redo: bool = False,
    log: Any = print,
) -> list[workers.Outcome]:
    """Narrate ``items`` into the bank's spoken map, ``parallel`` batches at once. Without
    ``redo``, an item another run has put in the map since it was listed is left alone."""

    folder = workers.worker_dir("exercise-narrator", worker)
    out = map_path(bank, lang)
    base = {
        "format": "exercise-narrator.request/1",
        "lang": lang,
        "guides": [{"name": one.name, "text": one.read_text(encoding="utf-8")} for one in guides],
    }

    def request(pending: list[dict[str, Any]]) -> dict[str, Any]:
        sent = []
        for item in pending:
            one = shown(item)
            if item["attempt"] > 1:
                one.update(
                    attempt=item["attempt"], problems=item["problems"], previous=item["previous"]
                )
            sent.append(one)
        return {**base, "exercises": sent}

    def entries(answer: dict[str, Any]) -> dict[str, Any]:
        return {
            str(one.get("id")): str(one.get("spoken") or "")
            for one in answer.get("entries") or []
            if isinstance(one, dict)
        }

    job = workers.Job(
        worker=folder,
        model=model,
        key=lambda item: str(item["id"]),
        request=request,
        entries=entries,
        check=lambda item, words: check(item, words, lang),
        write=lambda item, words: keep(out, str(item["id"]), words),
        state=state
        or workers.STATE
        / ("exercises-" + re.sub(r"[^A-Za-z0-9]+", "-", str(out.resolve())).strip("-")),
        log=log,
        keep_failed=False,
        wanted=None if redo else (lambda item: str(item["id"]) not in read_map(out)),
    )
    groups = [items[at : at + batch] for at in range(0, len(items), batch)]
    return workers.run(job, groups, workers=parallel, until=until, name="ex")
