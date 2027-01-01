"""A book narrated by a model, checked by script (bookkit narrate): the request, the retries of
only what failed, the entries written, the sections skipped, and what narration-check says of
them. The model is a fake: no test calls one."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import edit
from opscore import jsonschema

from bookkit import narrate as nr
from bookkit import narration, narration_check, workers
from bookkit.book import read

N1 = "01-numbers.md"
WORKER = Path(__file__).resolve().parents[3] / "workers" / "book-narrator"
SENTENCE = "This part says plainly what the book shows here."


def good(section: dict[str, Any], title: str = "A spoken title") -> dict[str, Any]:
    """An entry that passes: enough plain sentences for the section's word range."""
    low = section["word_range"]["min"]
    title_words = len(title.split())
    count = max(1, -(-(low - title_words) // len(SENTENCE.split())))
    lead = "Now try the exercises." if section["exercises"] else None
    if lead:
        count = max(1, count - 1)
    return {
        "locator": section["locator"],
        "title": title,
        "paragraphs": [{"sentences": [SENTENCE] * count}],
        "exercises_lead_in": lead,
        "notes": None,
    }


def bad(section: dict[str, Any]) -> dict[str, Any]:
    """An entry that fails: too short, and it reads the section's label."""
    return {**good(section), "paragraphs": [{"sentences": ["Section 1 is short."]}]}


class Fake:
    """``workers.ask``: each request kept, each section answered by ``answer``."""

    def __init__(self, answer: Callable[[dict[str, Any]], dict[str, Any] | None]) -> None:
        self.sent: list[dict[str, Any]] = []
        self.answer = answer

    def __call__(
        self, model: Any, worker: Path, request: dict[str, Any], keep: Path | None = None
    ) -> dict[str, Any]:
        self.sent.append(request)
        entries = [self.answer(one) for one in request["sections"]]
        return {"entries": [one for one in entries if one is not None]}


def run(
    book: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answer: Callable[[dict[str, Any]], dict[str, Any] | None] = good,
    lang: str = "en",
    only: tuple[str, ...] = (),
    redo: bool = False,
    state: str = "state",
) -> tuple[Fake, list[nr.Result]]:
    fake = Fake(answer)
    monkeypatch.setattr(workers, "ask", fake)
    found = read(book)
    guide = tmp_path / "NARRATION.md"
    guide.write_text("# How to narrate\n\nSay it plainly.\n", encoding="utf-8")
    todo = nr.todo(found, lang, nr.sections(found, lang, [N1], only), redo=redo)
    results = nr.narrate(
        found,
        lang,
        todo,
        workers.Model.parse("claude:fake"),
        [guide],
        parallel=1,
        worker=WORKER,
        state=tmp_path / state,
        log=lambda _line: None,
    )
    return fake, results


def test_the_request_is_the_input_schema_s(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")
    fake, _ = run(book, monkeypatch, tmp_path, lang="es")
    schema = json.loads((WORKER / "book-narrator.input.schema.json").read_text())
    request = fake.sent[0]
    assert jsonschema.validate(request, schema) == []
    assert request["format"] == "book-narrator.request/1"
    assert request["book"] == {"id": "arithmetic", "title": "Arithmetic"}
    assert (request["lang"], request["book_lang"]) == ("es", "en")
    assert request["guides"] == [
        {"name": "NARRATION.md", "text": "# How to narrate\n\nSay it plainly.\n"}
    ]
    sections = request["sections"]
    assert [s["locator"] for s in sections] == [f"{N1}#{a}" for a in ("1", "1.1", "1.1.1", "1.2")]
    sub = sections[2]
    assert sub["chapter"] == {"file": N1, "number": "1", "title": "Números"}
    assert sub["parents"] == [{"locator": f"{N1}#1.1", "title": "Valor posicional"}]
    assert sub["title"] == "Leer numerales" and sub["exercises"] == 1
    assert "```exercise" not in sub["text"] and "Leer numerales" in sub["text"]
    assert sub["original"] is not None and "Reading numerals" in sub["original"]
    assert sub["reading"].startswith("Leer numerales.")
    assert (sub["attempt"], sub["problems"], sub["previous"]) == (1, [], None)
    assert all(not key.startswith("_") for s in sections for key in s)


def test_the_word_range_is_what_narration_check_does_not_fail() -> None:
    for source in (0, 1, 10, 49, 50, 51, 200):
        low, high = nr.word_range(source)
        for words in (low, high):
            found = narration_check.length_problem(words, source)
            assert found is None or found[0] is False, (source, words)
        if source:
            assert narration_check.length_problem(high + 1, source) is not None
            if low:
                assert narration_check.length_problem(low - 1, source) is not None


def test_only_the_failed_are_sent_again_and_one_failing_three_times_is_written_and_listed(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")

    def answer(section: dict[str, Any]) -> dict[str, Any]:
        anchor = section["locator"].partition("#")[2]
        if anchor == "1.2" or (anchor == "1.1" and section["attempt"] == 1):
            return bad(section)
        return good(section)

    fake, results = run(book, monkeypatch, tmp_path, answer)
    assert [[s["locator"].partition("#")[2] for s in r["sections"]] for r in fake.sent] == [
        ["1", "1.1", "1.1.1", "1.2"],
        ["1.1", "1.2"],
        ["1.2"],
    ]
    retried = fake.sent[1]["sections"][0]
    assert retried["attempt"] == 2 and retried["problems"]
    assert retried["previous"].startswith('## <a id="1.1"></a>A spoken title\n<!-- source: ')
    status = {r.locator.partition("#")[2]: r.status for r in results}
    assert status == {
        "1": "passed",
        "1.1": "passed on attempt 2",
        "1.1.1": "passed",
        "1.2": "written with problems",
    }
    last = next(r for r in results if r.locator.endswith("#1.2"))
    assert any("words, outside" in p for p in last.problems)
    assert any("label and number" in p for p in last.problems)
    told = narration.read(narration.path(book, "en", N1))
    assert list(told.entries) == ["1", "1.1", "1.1.1", "1.2"]  # the failing one is written too


def test_a_section_never_answered_is_not_written(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")
    only = (f"{N1}#1.1",)
    fake, results = run(book, monkeypatch, tmp_path, lambda _s: None, only=only)
    assert len(fake.sent) == 3
    assert [(r.status, r.problems) for r in results] == [
        ("not written", ["no entry for this item"])
    ]
    assert not narration.path(book, "en", N1).exists()


def test_an_entry_is_written_with_its_stamp_and_its_exercises_mark(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")
    run(book, monkeypatch, tmp_path, only=(f"{N1}#1.1.1",))
    found = {s["locator"]: s for s in nr.sections(read(book), "en", [N1])}[f"{N1}#1.1.1"]
    text = narration.path(book, "en", N1).read_text(encoding="utf-8")
    words = found["_words"]
    count = len(good(found)["paragraphs"][0]["sentences"])
    assert text == (
        '### <a id="1.1.1"></a>A spoken title\n'
        f"<!-- source: {found['_source']} words: {words} -->\n\n"
        + " ".join([SENTENCE] * count)
        + "\n\nNow try the exercises.\n\n[[exercises]]\n"
    )


def test_a_fresh_entry_is_skipped_and_a_stale_one_is_not(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")
    run(book, monkeypatch, tmp_path)
    found = read(book)
    assert nr.todo(found, "en", nr.sections(found, "en", [N1])) == []
    assert len(nr.todo(found, "en", nr.sections(found, "en", [N1]), redo=True)) == 4
    edit(book / N1, "A digit's value depends on its place", "A digit's worth depends on its place")
    found = read(book)
    assert [s["locator"] for s in nr.todo(found, "en", nr.sections(found, "en", [N1]))] == [
        f"{N1}#1.1"
    ]
    # Taken again by a run on the same state: its claim is of the old source.
    fake, results = run(book, monkeypatch, tmp_path)
    assert [r.locator for r in results] == [f"{N1}#1.1"] and len(fake.sent) == 1


def test_an_entry_is_replaced_in_place_and_a_new_one_goes_in_book_order(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")
    target = narration.path(book, "en", N1)
    target.parent.mkdir(parents=True)
    target.write_text(
        "<!-- kept: a note for writers -->\n\n"
        '## <a id="1.1"></a>Old title\n<!-- source: 000000000000 words: 3 -->\n\nOld words.\n\n'
        '## <a id="1.2"></a>Kept title\n<!-- source: 111111111111 words: 3 -->\n\nKept words.\n',
        encoding="utf-8",
    )

    def answer(section: dict[str, Any]) -> dict[str, Any]:
        return good(section, title="New title")

    run(book, monkeypatch, tmp_path, answer, only=(f"{N1}#1.1", f"{N1}#1.1.1"))
    text = target.read_text(encoding="utf-8")
    assert text.startswith('<!-- kept: a note for writers -->\n\n## <a id="1.1"></a>New title\n')
    assert "Old words." not in text and "Kept words." in text
    told = narration.read(target)
    assert list(told.entries) == ["1.1", "1.1.1", "1.2"]
    assert told.entries["1.2"].title == "Kept title"
    assert told.problems == []
    assert "\n\n\n" not in text


def test_what_is_written_passes_narration_check(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")
    for lang in ("en", "es"):
        _, results = run(book, monkeypatch, tmp_path, lang=lang, state=f"state-{lang}")
        assert all(r.status == "passed" for r in results)
        report = narration_check.check(read(book), lang, N1)
        assert report.problems == [], report.lines()
        assert {e.state for e in report.entries} == {"fresh"}
        assert len(report.entries) == 4


@pytest.mark.parametrize(
    "paragraph, problem",
    [
        ("It uses *stars* to stress a word.", "Markdown or a formula sign"),
        ("As you can see, the digit stands for fifty here.", "points at the page"),
        ('A <span lang="es">cifra sin cerrar.', "span"),
        ("In short, digits matter and places matter too.", "summary"),
        ("Wrong: two plus three times four is twenty.", "Wrong/Right labels"),
        ("Here is the rule:", "ends on a colon"),
        ("The sound is ʃ, as in the word she.", "IPA"),
        ("x" * 201 + ".", "characters"),
    ],
)
def test_what_a_script_can_measure_blocks(paragraph: str, problem: str) -> None:
    section = {
        "locator": f"{N1}#1.1",
        "word_range": {"min": 1, "max": 100},
        "exercises": 0,
        "_lang": "en",
        "_examples": [],
        "_marked": False,
        "_units": [],
    }
    entry = {
        "title": "A title",
        "paragraphs": [{"sentences": [paragraph]}],
        "exercises_lead_in": None,
    }
    assert any(problem in one for one in nr.check(section, entry)), nr.check(section, entry)


def test_every_example_is_copied_whole_in_a_span_of_its_language() -> None:
    text = (
        '## <a id="1.1"></a>1.1 Título\n\nPor ejemplo: <span lang="en">She helps me.</span> '
        "y *It is cold today.* Plantillas no: *I'm a...*\n"
    )
    blocks = [{"kind": "explain", "wrong": "She calls to I.", "right": "She calls me."}]
    found = nr.examples(text, blocks, "es")
    assert found == ["She calls to I.", "She calls me.", "She helps me.", "It is cold today."]
    section = {
        "locator": f"{N1}#1.1",
        "word_range": {"min": 1, "max": 200},
        "exercises": 1,
        "_lang": "es",
        "_examples": found,
        "_marked": True,
        "_units": sorted(nr.source_units(text)),
    }
    said = [
        'Se dice así: <span lang="en">She calls me.</span>',
        'No se dice: <span lang="en">She calls to I.</span>',
        'Otro: <span lang="en">She helps me.</span>',
        'Y también: <span lang="en">It is cold today.</span>',
    ]
    entry = {
        "title": "Los pronombres",
        "paragraphs": [{"sentences": said}],
        "exercises_lead_in": "Ahora practica.",
    }
    assert nr.check(section, entry) == []
    entry["paragraphs"] = [{"sentences": said[:3] + ["Y también: It is cold today."]}]
    entry["exercises_lead_in"] = None
    problems = nr.check(section, entry)
    assert any("It is cold today." in p for p in problems)
    assert any("leads into them" in p for p in problems)


def test_warnings_never_block(
    copy_book: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    book = copy_book("good")

    def answer(section: dict[str, Any]) -> dict[str, Any]:
        entry = good(section, title="Un título")
        entry["paragraphs"].append({"sentences": ["Aquí she dice algo en la sección."]})
        return entry

    _, results = run(book, monkeypatch, tmp_path, answer, lang="es", only=(f"{N1}#1.1",))
    assert results[0].status == "passed"
    assert any("'she'" in w for w in results[0].warnings)


def test_batches_stay_in_one_chapter_and_under_their_size() -> None:
    def one(file: str, n: int) -> dict[str, Any]:
        return {"chapter": {"file": file}, "text": "x" * n, "original": None, "reading": ""}

    found = [one("01.md", 10)] * 3 + [one("02.md", 10)] + [one("02.md", nr.BATCH_CHARS)]
    assert [len(g) for g in nr.groups(found, 2)] == [2, 1, 1, 1]


def test_the_command_rehearses_with_dry_run(
    copy_book: Callable[[str], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    from test_cli import run as cli_run

    book = copy_book("good")
    code, out = cli_run(
        capsys,
        "--json",
        "narrate",
        str(book),
        "--lang",
        "es",
        "--section",
        f"{N1}#1.2",
        "--dry-run",
    )
    assert code == 0
    data = json.loads(out)["data"]
    assert data["sections"] == [f"{N1}#1.2"] and data["batches"] == [[f"{N1}#1.2"]]
    code, _ = cli_run(capsys, "--json", "narrate", str(book), "--lang", "es")
    assert code != 0  # neither --chapter nor --section
    code, _ = cli_run(capsys, "--json", "narrate", str(book), "--chapter", N1)
    assert code != 0  # no guide
