"""``bookkit``: check a Markdown book, build its EPUB, export its bundle, scaffold it, serve it.

``--json`` and ``--quiet`` go before the subcommand. The scaffolding commands write files in
the book's working tree, so they are guarded like every write here: ``--dry-run`` shows what
would change, ``--confirm-prod-write`` writes.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml  # type: ignore[import-untyped]
from opscore.errors import NotFoundError, ValidationError
from opscore.guard import Consequence, WriteIntent, check_write
from opscore.output import Output, get_output, set_output

from bookkit import (
    audience,
    bundle,
    config,
    contents,
    epub,
    exercise_audio,
    exercise_narration,
    knowledge,
    narrate,
    narration_check,
    rules,
    scaffold,
    search,
    skill,
    spoken,
    workers,
)
from bookkit import audio as bookkit_audio
from bookkit.book import Book, SkillDeclaration, chapter_files, read, read_meta
from bookkit.errors import BookProblems, Restricted
from bookkit.library import Library, is_book

app = typer.Typer(
    name="bookkit",
    help="Books as structured sources: check, EPUB, bundle, scaffolding, MCP.",
    no_args_is_help=True,
    add_completion=False,
)
config_app = typer.Typer(help="The resolved configuration.", no_args_is_help=True)
app.add_typer(config_app, name="config")

BookArg = Annotated[Path, typer.Argument(help="The book's directory.")]
DryRun = Annotated[bool, typer.Option("--dry-run", help="Show what would be written.")]
Confirm = Annotated[bool, typer.Option("--confirm-prod-write", help="Really write the files.")]
AudienceOpt = Annotated[
    str | None,
    typer.Option(
        "--audience",
        help="Only what this audience (book.toml [[audiences]]) may see; a book that "
        "declares none is public and comes whole.",
    ),
]


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="Emit exactly one JSON envelope on stdout.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    set_output(Output(json_mode=json_mode, quiet=quiet))


def _report(data: Any, human: str, failed: list[str]) -> None:
    """A gate's result: the envelope, or one problem per line (never wrapped, so it greps)."""
    out = get_output()
    if out.json_mode:
        message = f"problems in {', '.join(failed)}" if failed else None
        out.result(data, ok=not failed, message=message)
    else:
        typer.echo(human)


def _book(path: Path) -> Book:
    if not path.is_dir():
        raise NotFoundError(f"{path} is not a directory")
    if not chapter_files(path):
        raise NotFoundError(f"{path} has no chapter files (NN-slug.md)")
    return read(path)


@app.command()
def check(
    books: Annotated[list[Path], typer.Argument(help="One or more book directories.")],
) -> None:
    """Every problem of each book: anchors, numbering, links, contents, hints, concept map,
    typed blocks, translations. Exits non-zero when there is one."""
    reports = [rules.check(_book(path)) for path in books]
    lines = []
    for report in reports:
        lines += [f"ERROR {p.render()}" for p in report.problems]
        lines += [f"WARN {p.render()}" for p in report.warnings]
        lines += [report.summary(), "OK" if report.ok else f"{len(report.problems)} error(s)"]
    failed = [r.book for r in reports if not r.ok]
    _report({"books": [r.as_dict() for r in reports]}, "\n".join(lines), failed)
    if failed:
        total = sum(len(r.problems) for r in reports)
        raise ValidationError(f"{total} problem(s) in {', '.join(failed)}")


@app.command("contents")
def contents_command(
    book: BookArg,
    write: Annotated[bool, typer.Option("--write", help="Write 00-contents.md.")] = False,
) -> None:
    """The generated `00-contents.md`: chapters, sections, subsections. A `Studied` column is
    carried over by locator."""
    found = _book(book)
    text = contents.render(found)
    if not write:
        get_output().result({"contents": text}, human=text.rstrip("\n"))
        return
    changed = contents.write(found)
    get_output().result(
        {"written": str(book / "00-contents.md"), "changed": changed},
        human=f"{'wrote' if changed else 'unchanged:'} {book / '00-contents.md'}",
    )


@app.command("epub")
def epub_command(
    books: Annotated[list[Path], typer.Argument(help="One or more book directories.")],
    out: Annotated[
        Path, typer.Option("--out", help="Where <id>.epub and html/<id>/ are written.")
    ] = Path("dist"),
    for_audience: AudienceOpt = None,
) -> None:
    """An EPUB 3 and an HTML copy of each book, then every check of the built EPUB. With
    --audience, a book that declares audiences is built as `<id>-<audience>.epub` from what
    that audience may see."""
    results = []
    found_books = [(path, _book(path)) for path in books]
    if for_audience:
        for _, found in found_books:  # refused before anything is written
            if not found.meta.public:
                audience.Visibility(found).require(for_audience)
    named: dict[str, list[str]] = {}
    for path, found in found_books:
        named.setdefault(_epub_id(found, for_audience), []).append(str(path))
    shared = {i: paths for i, paths in named.items() if len(paths) > 1}
    if shared:  # one --out: the second would replace the first's EPUB and HTML
        listed = "; ".join(f"{i}: {', '.join(paths)}" for i, paths in sorted(shared.items()))
        raise ValidationError(
            f"books share an id in one --out ({listed})",
            detail="give each a distinct `id` in its book.toml, or build them separately",
        )
    out.mkdir(parents=True, exist_ok=True)
    for path, found in found_books:
        with audience.view(found, for_audience) as shown:
            if shown.audience:
                who = audience.Visibility(shown).require(shown.audience)
                shown.meta = dataclasses.replace(
                    shown.meta,
                    id=_epub_id(found, for_audience),
                    title=f"{shown.meta.title} ({who.title})",
                )
            try:
                built = epub.build(shown, out)
            except ValueError as exc:  # a book the build refuses: an error, not a traceback
                raise ValidationError(f"{path}: {exc}") from None
        built.problems += epub.epubcheck(built.epub)
        results.append(built)
    lines = []
    for built in results:
        status = "ok" if not built.problems else f"{len(built.problems)} problem(s)"
        lines.append(
            f"wrote {built.epub} ({built.epub.stat().st_size / 1024:.0f} KB, {built.pages} "
            f"pages) - checks {status}"
        )
        lines += [f"  PROBLEM: {p}" for p in built.problems[:20]]
    failed = [str(b.epub) for b in results if b.problems]
    _report({"books": [b.as_dict() for b in results]}, "\n".join(lines), failed)
    if failed:
        raise ValidationError(f"the built EPUB fails its checks: {', '.join(failed)}")


def _epub_id(book: Book, for_audience: str | None) -> str:
    """The name of a book's EPUB: its id, and the audience's for a view of one."""
    if for_audience and not book.meta.public:
        return f"{book.meta.id}-{for_audience}"
    return book.meta.id


@app.command()
def export(
    book: BookArg,
    target: Annotated[
        str, typer.Option("--json", "--out", help="Where to write the bundle; - for stdout.")
    ],
    with_spoken: Annotated[
        bool,
        typer.Option("--spoken", help="Add each language's spoken text (`spoken` in the bundle)."),
    ] = False,
    for_audience: AudienceOpt = None,
) -> None:
    """The book bundle (bundle-v1.schema.json). Refused for a book that fails its check.
    With --audience, only what that audience may see."""
    data = bundle.export(_book(book), spoken=with_spoken, audience=for_audience)
    text = bundle.dumps(data)
    if target == "-":
        sys.stdout.write(text)
        return
    Path(target).write_text(text, encoding="utf-8")
    get_output().result(
        {
            "written": target,
            "bytes": len(text.encode()),
            "outline": len(data["outline"]),
            "blocks": len(data["blocks"]),
        },
        human=f"wrote {target}: {len(data['outline'])} sections, {len(data['blocks'])} blocks",
    )


def _speak(found: Book, lang: str | None) -> spoken.Spoken:
    try:
        return spoken.speak(found, lang)
    except ValueError as exc:
        raise NotFoundError(str(exc)) from None


@app.command("spoken")
def spoken_command(
    book: BookArg,
    out: Annotated[Path, typer.Option("--out", help="Where the NN-slug.txt files are written.")],
    lang: Annotated[
        str | None,
        typer.Option("--lang", help="The book's language (default) or a translation's."),
    ] = None,
    for_audience: AudienceOpt = None,
) -> None:
    """The text a voice reads, one plain-text file per chapter: formulas in words, each
    exercise read with its answer and solution right after it. What it cannot say
    confidently is counted; list it with `spoken-check`. With --audience, only what that
    audience may hear."""
    with audience.view(_book(book), for_audience) as shown:
        found = _speak(shown, lang)
        shown_book = shown
    written = spoken.write(found, out)
    unsaid = len(found.unsaid)
    get_output().result(
        {
            "book": found.book,
            "lang": found.lang,
            "written": [str(p) for p in written],
            "unsaid": unsaid,
            "sections": [s.as_dict() for s in spoken.sections(found, shown_book)],
        },
        human=(
            f"wrote {len(written)} chapters of {found.book} ({found.lang}) to {out}"
            + (f"; {unsaid} item(s) not said confidently: bookkit spoken-check" if unsaid else "")
        ),
    )


@app.command("spoken-check")
def spoken_check(
    books: Annotated[list[Path], typer.Argument(help="One or more book directories.")],
    lang: Annotated[
        str | None,
        typer.Option(
            "--lang", help="Only this language; default the book's and every translation's."
        ),
    ] = None,
) -> None:
    """Every code span, formula, block, answer or figure the spoken text cannot say
    confidently, by locator: give each its words in spoken/<lang>.json, or a `spoken` block
    after the block. Exits non-zero when there is one. Not part of `check`."""
    results: list[spoken.Spoken] = []
    for path in books:
        found = _book(path)
        for language in [lang] if lang else spoken.languages(found):
            results.append(_speak(found, language))
    lines = []
    for result in results:
        lines += [f"UNSAID {u.render()}" for u in result.unsaid]
        lines += [f"MAYBE {u.render()} ({u.reason})" for u in result.maybe]
        distinct = result.as_dict()["distinct"]
        lines.append(
            f"{result.book} ({result.lang}): {len(result.chapters)} chapters, "
            f"{len(result.unsaid)} unsaid ({distinct} distinct)"
        )
    failed = sorted({f"{r.book} ({r.lang})" for r in results if r.unsaid})
    _report({"books": [r.as_dict() for r in results]}, "\n".join(lines), failed)
    if failed:
        total = sum(len(r.unsaid) for r in results)
        raise ValidationError(f"{total} item(s) not said confidently in {', '.join(failed)}")


@app.command("narration-source")
def narration_source(
    book: BookArg,
    lang: Annotated[
        str | None,
        typer.Option("--lang", help="The book's language (default) or a translation's."),
    ] = None,
    chapter: Annotated[
        str | None, typer.Option("--chapter", help="Only this chapter file (01-x.md).")
    ] = None,
) -> None:
    """What a narration of each heading replaces: the player's reading of its heading and
    its own text without its exercises (runs as `<span lang>`), its `source` and `words` for
    the entry's stamp, and its exercises' ids. The text a narrator works from; the state of
    each narration entry is `spoken --json`'s `narration`."""
    found = _book(book)
    try:
        items = spoken.narration_sources(found, lang, chapter)
    except ValueError as exc:
        raise NotFoundError(str(exc)) from None
    lines = []
    for item in items:
        lines.append(
            f"{item.locator} (level {item.level}) <!-- source: {item.source} "
            f"words: {item.words} -->  exercises: {len(item.exercises)}"
        )
        lines.append(spoken.html_marks(item.marked))
        lines.append("")
    get_output().result(
        {
            "book": found.meta.id,
            "lang": lang or found.meta.language,
            "sections": [i.as_dict() for i in items],
        },
        human="\n".join(lines),
    )


@app.command("narration-check")
def narration_check_command(
    book: BookArg,
    lang: Annotated[
        str | None,
        typer.Option(
            "--lang", help="Only this language; default the book's and every translation's."
        ),
    ] = None,
    chapter: Annotated[
        str | None, typer.Option("--chapter", help="Only this chapter file (01-x.md).")
    ] = None,
) -> None:
    """Everything wrong with a book's narration: its form, entries that are stale or were
    never stamped, a length far from its source's, and what the spoken text cannot say
    (`spoken-check`). Sections not narrated are listed, and do not fail. Exits non-zero on
    an error."""
    found = _book(book)
    if chapter and chapter not in {c.file for c in found.text.chapters}:
        raise NotFoundError(f"{found.meta.id} has no chapter {chapter}")
    try:
        reports = [
            narration_check.check(found, language, chapter)
            for language in ([lang] if lang else spoken.languages(found))
        ]
    except ValueError as exc:
        raise NotFoundError(str(exc)) from None
    stray = [] if lang or chapter else narration_check.stray(found)
    lines = [f"ERROR {p.render()}" for p in stray]
    for report in reports:
        lines += report.lines()
    failed = [f"{found.meta.id} ({r.lang})" for r in reports if not r.ok]
    if stray:
        failed.insert(0, found.meta.id)
    _report(
        {
            "book": found.meta.id,
            "problems": [p.as_dict() for p in stray],
            "languages": [r.as_dict() for r in reports],
        },
        "\n".join(lines),
        failed,
    )
    if failed:
        total = len(stray) + sum(len(r.problems) + len(r.unsaid) for r in reports)
        raise ValidationError(f"{total} problem(s) in the narration of {', '.join(failed)}")


def _unwritable(exc: OSError) -> str:
    return (
        f"cannot write {exc.filename} ({exc.strerror}): a run keeps its state under "
        f"{workers.STATE}; set {workers.STATE_ENV} to a folder that can be written"
    )


@app.command("narrate-exercises")
def narrate_exercises(
    bank: Annotated[Path, typer.Argument(help="The exercise bank: a JSON list of exercises.")],
    lang: Annotated[
        str, typer.Option("--lang", help="The language of the words (the course's).")
    ] = "en",
    where: Annotated[
        list[str] | None,
        typer.Option("--where", help="FIELD=VALUE (FIELD may be a|b, any of them); repeatable."),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", help="The model, as the worker command names it; default its own."),
    ] = None,
    worker_command: Annotated[
        str | None,
        typer.Option(
            "--worker-command",
            help="The command that asks the worker (default $BOOKKIT_WORKER_COMMAND).",
        ),
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="The model's reasoning effort.")
    ] = "low",
    batch: Annotated[int, typer.Option("--batch", help="Exercises per request.")] = 20,
    parallel: Annotated[int, typer.Option("--workers", help="Requests at once.")] = 4,
    until: Annotated[
        str | None, typer.Option("--until", help="HH:MM: no batch starts after it.")
    ] = None,
    limit: Annotated[
        int | None, typer.Option("--limit", help="At most this many exercises.")
    ] = None,
    redo: Annotated[
        bool, typer.Option("--redo", help="Narrate again those already in the map.")
    ] = False,
    guides: Annotated[
        list[Path] | None,
        typer.Option("--guide", help="A house guide sent with each request; repeatable."),
    ] = None,
    worker: Annotated[
        Path | None,
        typer.Option(
            "--worker-dir",
            help="The exercise-narrator worker's folder, or workers/ that holds it; "
            "default this checkout's.",
        ),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Only say what would be narrated.")
    ] = False,
) -> None:
    """Write what a voice says to set each exercise of a bank into its spoken map,
    `spoken/<lang>.json` beside it, with the exercise-narrator worker: batches sent several at
    once, each answer checked by script, only the exercises that failed sent again (three
    attempts in all); one that still fails is left out, and listed. Several runs on the same
    bank share the work out."""
    if not bank.is_file():
        raise NotFoundError(f"no exercise bank at {bank}")
    wanted: dict[str, str] = {}
    for one in where or []:
        field_name, equals, value = one.partition("=")
        if not equals or not field_name:
            raise ValidationError(f"--where takes FIELD=VALUE, not {one!r}")
        wanted[field_name] = value
    try:
        chosen = workers.Model.parse(model, effort, worker_command)
        items = exercise_narration.todo(bank, lang, wanted, redo=redo, limit=limit)
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    out = exercise_narration.map_path(bank, lang)
    if dry_run:
        get_output().result(
            {"bank": str(bank), "map": str(out), "exercises": [str(i["id"]) for i in items]},
            human=f"{len(items)} exercise(s) to narrate into {out}",
        )
        return
    try:
        results = exercise_narration.narrate(
            bank,
            lang,
            items,
            chosen,
            batch=batch,
            parallel=parallel,
            until=workers.deadline(until),
            guides=guides or (),
            worker=worker,
            redo=redo,
            log=lambda line: print(line, file=sys.stderr, flush=True),
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    except OSError as exc:  # the runs' state, or the map, cannot be written
        raise ValidationError(_unwritable(exc)) from None
    failed = [r for r in results if r.problems]
    lines = [f"{len(results) - len(failed)} of {len(results)} narrated into {out}"]
    lines += [f"left out {r.key}: {'; '.join(r.problems)}" for r in failed]
    get_output().result(
        {
            "map": str(out),
            "narrated": [r.key for r in results if not r.problems],
            "left_out": [{"id": r.key, "problems": r.problems} for r in failed],
        },
        human="\n".join(lines),
    )


@app.command("exercise-audio")
def exercise_audio_command(
    bank: Annotated[Path, typer.Argument(help="The exercise bank: a JSON list of exercises.")],
    out: Annotated[
        Path, typer.Option("--out", help="Where the .ogg files and manifest.json go (not in git).")
    ],
    lang: Annotated[
        str, typer.Option("--lang", help="The spoken map's language (spoken/<lang>.json).")
    ] = "en",
    where: Annotated[
        list[str] | None,
        typer.Option("--where", help="FIELD=VALUE (FIELD may be a|b, any of them); repeatable."),
    ] = None,
    exercise: Annotated[
        list[str] | None,
        typer.Option("--id", help="Only this exercise, again for more; the others are kept."),
    ] = None,
    voice: Annotated[
        str, typer.Option("--voice", help="Passed to the command as --voice; none by default.")
    ] = "",
    tts_command: Annotated[
        str | None,
        typer.Option("--tts-command", help=f"As in `audio`; default ${bookkit_audio.TTS_ENV}."),
    ] = None,
    bitrate: Annotated[
        str, typer.Option("--bitrate", help="The Opus bitrate of each file, like 48k (default).")
    ] = "48k",
) -> None:
    """Each exercise's spoken text (its spoken map, from narrate-exercises) said by the
    audiobook's voice: one Ogg Opus file per exercise, OUT/<id>.ogg, and manifest.json with
    each file's length, hashes and sentences. Only what changed is said and encoded again."""
    if not bank.is_file():
        raise NotFoundError(f"no exercise bank at {bank}")
    wanted: dict[str, str] = {}
    for one in where or []:
        field_name, equals, value = one.partition("=")
        if not equals or not field_name:
            raise ValidationError(f"--where takes FIELD=VALUE, not {one!r}")
        wanted[field_name] = value
    try:
        built = exercise_audio.build(
            bank,
            out,
            lang=lang,
            where=wanted,
            ids=exercise or None,
            voice=voice,
            tts=tts_command,
            bitrate=bitrate,
            log=lambda line: print(line, file=sys.stderr, flush=True),
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    items = built.manifest["items"]
    seconds = sum(i["seconds"] for i in items)
    get_output().result(
        {**built.manifest, "said": built.said, "encoded": built.encoded, "removed": built.removed},
        human=(
            f"{len(items)} exercise file(s) in {out}, {seconds / 60:.1f} min; "
            f"{built.said} sentence(s) said, {built.encoded} file(s) encoded"
        ),
    )


@app.command("narrate")
def narrate_command(
    book: BookArg,
    lang: Annotated[
        str | None,
        typer.Option("--lang", help="The narration's language: the book's or a translation's."),
    ] = None,
    chapters: Annotated[
        list[str] | None,
        typer.Option("--chapter", help="A chapter file (01-x.md) to narrate; repeatable."),
    ] = None,
    section_locators: Annotated[
        list[str] | None,
        typer.Option("--section", help="A section (01-x.md#1.2) to narrate; repeatable."),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", help="The model, as the worker command names it; default its own."),
    ] = None,
    worker_command: Annotated[
        str | None,
        typer.Option(
            "--worker-command",
            help="The command that asks the worker (default $BOOKKIT_WORKER_COMMAND).",
        ),
    ] = None,
    effort: Annotated[
        str | None, typer.Option("--effort", help="The model's reasoning effort.")
    ] = None,
    batch: Annotated[int, typer.Option("--batch", help="Sections per request.")] = 10,
    parallel: Annotated[int, typer.Option("--workers", help="Requests at once.")] = 3,
    until: Annotated[
        str | None, typer.Option("--until", help="HH:MM: no batch starts after it.")
    ] = None,
    guides: Annotated[
        list[Path] | None,
        typer.Option(
            "--guide", help="A narration guide, sent whole, in the order given; repeatable."
        ),
    ] = None,
    redo: Annotated[
        bool, typer.Option("--redo", help="Narrate again sections with a fresh entry.")
    ] = False,
    worker: Annotated[
        Path | None,
        typer.Option(
            "--worker-dir",
            help="The book-narrator worker's folder, or workers/ that holds it; "
            "default this checkout's.",
        ),
    ] = None,
    state: Annotated[
        Path | None,
        typer.Option("--state", help="Where the run's requests, answers and claims are kept."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Only say what would be narrated.")
    ] = False,
) -> None:
    """Narrate a book's sections into `narration/<lang>/` with the book-narrator worker:
    batches in book order, several at once, each entry checked by script, only the sections
    that failed sent again (three attempts in all); one that still fails after the third is
    written as it came, and listed. Without `--redo`, a section with a fresh entry is left
    as it is. Several runs on the same sections share the work out."""
    found = _book(book)
    language = lang or found.meta.language
    if language not in spoken.languages(found):
        raise NotFoundError(f"{found.meta.id} is not in {language!r}")
    if bool(chapters) == bool(section_locators):
        raise ValidationError("give --chapter or --section (one of them, repeatable)")
    text = found.text if language == found.meta.language else found.translations[language]
    known = [c.file for c in text.chapters]
    wanted = list(section_locators or [])
    files = list(dict.fromkeys(chapters or [one.partition("#")[0] for one in wanted]))
    for file in files:
        if file not in known:
            raise NotFoundError(f"{found.meta.id} has no chapter {file}")
    files = [file for file in known if file in files]
    chosen_sections = narrate.sections(found, language, files, wanted)
    missing = sorted(set(wanted) - {one["locator"] for one in chosen_sections})
    if missing:
        raise NotFoundError(f"{found.meta.id} has no section {', '.join(missing)}")
    todo = narrate.todo(found, language, chosen_sections, redo=redo)
    pending = {one["locator"] for one in todo}
    skipped = [one["locator"] for one in chosen_sections if one["locator"] not in pending]
    if dry_run:
        batches = list(narrate.groups(todo, batch))
        get_output().result(
            {
                "book": found.meta.id,
                "lang": language,
                "sections": [one["locator"] for one in todo],
                "batches": [[one["locator"] for one in group] for group in batches],
                "skipped": skipped,
            },
            human=f"{len(todo)} section(s) to narrate in {len(batches)} batch(es), "
            f"{len(skipped)} with a fresh entry left as they are",
        )
        return
    if not guides:
        raise ValidationError("give the book's narration guides: --guide FILE (repeatable)")
    for one in guides:
        if not one.is_file():
            raise NotFoundError(f"no guide at {one}")
    try:
        chosen = workers.Model.parse(model, effort, worker_command)
        results = narrate.narrate(
            found,
            language,
            todo,
            chosen,
            guides,
            batch=batch,
            parallel=parallel,
            until=workers.deadline(until),
            worker=worker,
            state=state,
            log=lambda line: print(line, file=sys.stderr, flush=True),
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    except OSError as exc:  # the runs' state, or the map, cannot be written
        raise ValidationError(_unwritable(exc)) from None
    lines = [
        f"{r.locator}: {r.status}" + (f": {'; '.join(r.problems)}" if r.problems else "")
        for r in results
    ]
    written = [r for r in results if r.written]
    passed = [r for r in written if not r.problems]
    lines.append(
        f"{len(passed)} passed, {len(written) - len(passed)} written with problems, "
        f"{len(results) - len(written)} not written, {len(skipped)} left as they are"
    )
    get_output().result(
        {
            "book": found.meta.id,
            "lang": language,
            "sections": [r.as_dict() for r in results],
            "skipped": skipped,
        },
        human="\n".join(lines),
    )


@app.command("audio-sample")
def audio_sample(
    book: BookArg,
    section: Annotated[
        str, typer.Option("--section", help="The section to say: its locator, 01-x.md#1.2.")
    ],
    out: Annotated[Path, typer.Option("--out", help="The .ogg file to write (not in git).")],
    lang: Annotated[
        str | None,
        typer.Option("--lang", help="The book's language (default) or a translation's."),
    ] = None,
    voice: Annotated[
        str, typer.Option("--voice", help="Passed to the command as --voice; none by default.")
    ] = "",
    tts_command: Annotated[
        str | None,
        typer.Option("--tts-command", help=f"As in `audio`; default ${bookkit_audio.TTS_ENV}."),
    ] = None,
    for_audience: AudienceOpt = None,
) -> None:
    """One section said into a file, as `audio` would say it, narration included: what to
    listen to before building a book. It never plays anything."""
    with audience.view(_book(book), for_audience) as shown:
        try:
            item = bookkit_audio.sample(
                shown, section, out, lang=lang, voice=voice, tts=tts_command
            )
        except ValueError as exc:  # a language the book is not in
            raise NotFoundError(str(exc)) from None
    get_output().result(
        {"book": shown.meta.id, "lang": lang or shown.meta.language, **item.as_dict()},
        human=f"wrote {out}: {item.locator}, {item.seconds:.1f} s",
    )


def _part(given: str | None) -> tuple[int, int] | None:
    if not given:
        return None
    k, sep, n = given.partition("/")
    if not sep or not k.isdigit() or not n.isdigit():
        raise ValidationError(f"--part must be K/N, such as 2/3, not {given!r}")
    return int(k), int(n)


@app.command("audio")
def audio_command(
    book: BookArg,
    out: Annotated[
        Path, typer.Option("--out", help="Where the .ogg files and manifest.json go (not in git).")
    ],
    lang: Annotated[
        str | None,
        typer.Option("--lang", help="The book's language (default) or a translation's."),
    ] = None,
    per: Annotated[
        str, typer.Option("--per", help="One file per section (default), chapter or book.")
    ] = "section",
    voice: Annotated[
        str, typer.Option("--voice", help="Passed to the command as --voice; none by default.")
    ] = "",
    tts_command: Annotated[
        str | None,
        typer.Option(
            "--tts-command",
            help=f"Called per segment as CMD --lang L --out F.wav [--voice V] [--mention], "
            f"the text on stdin; default ${bookkit_audio.TTS_ENV}.",
        ),
    ] = None,
    for_audience: AudienceOpt = None,
    one_voice: Annotated[
        bool,
        typer.Option(
            "--one-voice",
            help="Say each paragraph in one call, in the item's language, a run in another "
            "language between « and »: for a voice that speaks both and is told how to say them.",
        ),
    ] = False,
    chapter: Annotated[
        str | None,
        typer.Option(
            "--chapter", help="Only this chapter's items (NN-slug.md), in an OUT of their own."
        ),
    ] = None,
    part: Annotated[
        str | None,
        typer.Option(
            "--part",
            help="K/N: only the K-th of N consecutive parts of the items, in an OUT of their "
            "own, so N builds can run at once (each with its own voice worker).",
        ),
    ] = None,
    section: Annotated[
        list[str] | None,
        typer.Option(
            "--section",
            help="Only this item (01-x.md#1.2), again for more, in an OUT of their own: to say "
            "one section again without the rest of its chapter.",
        ),
    ] = None,
    runs: Annotated[
        bool,
        typer.Option(
            "--runs",
            help="With --one-voice, give the command each paragraph's runs as JSON on stdin "
            "({lang, runs: [{lang, text, mention?}]}) with --runs, instead of the text with "
            "the other language between quotes: for a command that says each run its own way.",
        ),
    ] = False,
    bitrate: Annotated[
        str,
        typer.Option(
            "--bitrate", help="The Opus bitrate of each file, like 48k (default) or 128k."
        ),
    ] = "48k",
) -> None:
    """The audiobook: the spoken text said by a local voice, one Ogg Opus file per section
    (or chapter, or book), and manifest.json with each file's length, hashes and segments.
    Only what changed is said and encoded again. With --audience, only what it may hear."""
    with audience.view(_book(book), for_audience) as shown:
        try:
            built = bookkit_audio.build(
                shown,
                out,
                lang=lang,
                per=per,
                voice=voice,
                tts=tts_command,
                audience=for_audience,
                one=one_voice,
                chapter=chapter,
                part=_part(part),
                sections=section or None,
                runs=runs,
                bitrate=bitrate,
            )
        except ValueError as exc:  # a language the book is not in
            raise NotFoundError(str(exc)) from None
    items = built.manifest["items"]
    seconds = sum(i["seconds"] for i in items)
    get_output().result(
        {**built.manifest, "said": built.said, "encoded": built.encoded, "removed": built.removed},
        human=(
            f"{len(items)} file(s) of {built.manifest['book']} ({built.manifest['lang']}) in "
            f"{out}, {seconds / 60:.1f} min; {built.said} segment(s) said, "
            f"{built.encoded} file(s) encoded"
        ),
    )


@app.command("audiences")
def audiences_command(
    book: BookArg,
    topic: Annotated[
        str | None,
        typer.Option(
            "--topic",
            help="A locator, block id, concept id, or words of a title: who may know it.",
        ),
    ] = None,
) -> None:
    """The book's audiences, or for a question's topic the parts that answer it and the
    audiences that may know each."""
    found = _book(book)
    if topic is None:
        seen = audience.Visibility(found)
        rows = [
            {**a.as_dict(), "knows": seen.listed(seen.knows[a.id])} for a in found.meta.audiences
        ]
        human = "\n".join(f"{a['id']}: {a['title']} (knows {', '.join(a['knows'])})" for a in rows)
        get_output().result(
            {"book": found.meta.id, "audiences": rows},
            human=human or f"{found.meta.id} declares no audiences: it is public",
        )
        return
    matches = audience.who_may_know(found, topic)
    lines = [
        f"{m['kind']} {m['ref']} ({m['title']}): "
        + ("everyone" if m["audiences"] is None else ", ".join(m["audiences"]) or "nobody")
        for m in matches
    ]
    get_output().result(
        {"book": found.meta.id, "topic": topic, "matches": matches},
        human="\n".join(lines) or f"nothing in {found.meta.id} matches {topic!r}",
    )


@app.command("search")
def search_command(
    where: Annotated[
        Path, typer.Argument(help="A book's directory, or a library (books anywhere under it).")
    ],
    query: Annotated[str, typer.Argument(help="The words to look for.")],
    for_audience: Annotated[
        str | None,
        typer.Option(
            "--audience",
            help="Search only what this audience may see; a library's books not written for "
            "it are left out.",
        ),
    ] = None,
    lang: Annotated[
        str | None, typer.Option("--lang", help="Only this language (a book's or a translation's).")
    ] = None,
    limit: Annotated[int, typer.Option("--limit", help="The most hits.")] = search.DEFAULT_LIMIT,
) -> None:
    """Ranked sections and typed blocks for words: BM25 with heading and term boosts and
    English and Spanish stemming, over one book or every book of a library."""
    if not where.is_dir():
        raise NotFoundError(f"{where} is not a directory")
    if is_book(where):
        books, named = [(read_meta(where, []).id, where)], True
    else:
        books, named = list(Library(where, nested=True).books().items()), False
    served = search.served(books, for_audience, None, named=named)
    found = search.search(served, query, language=lang, limit=search.limit_of(limit))
    lines = [
        f"{h['score']:7.3f}  {h['book']} {h['locator']} [{h['language']}] {h['kind']}"
        + (f" {h['id']}" if h["id"] else "")
        + f" - {h['heading']}\n         {h['snippet']}"
        for h in found["hits"]
    ]
    get_output().result(found, human="\n".join(lines) or f"nothing matches {query!r}")


def _where(where: Path) -> tuple[list[tuple[str, Path]], bool]:
    """A book's directory (that book) or a library (every book anywhere under it)."""
    if not where.is_dir():
        raise NotFoundError(f"{where} is not a directory")
    if is_book(where):
        return [(read_meta(where, []).id, where)], True
    return list(Library(where, nested=True).books().items()), False


WhereArg = Annotated[
    Path, typer.Argument(help="A book's directory, or a library (books anywhere under it).")
]


@app.command("refs")
def refs_command(
    where: WhereArg,
    source: Annotated[
        Path,
        typer.Option(
            "--from",
            help="A JSON list of references: a locator, a block id, procedure/step, "
            "entity.attr, matrix/row/column, each `book:`-prefixed across a library.",
        ),
    ],
) -> None:
    """Whether each reference from outside the books still names something: ok, retired
    (book.toml lists it) or missing; and every `book:id` the books themselves name that the
    library lacks. Exits non-zero when one is not ok."""
    found = [(n, _book(p)) for n, p in _where(where)[0]]
    books = {b.meta.id: b for _, b in found}
    try:
        cited = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError(f"{source} is not a JSON list of references: {exc}") from exc
    if not isinstance(cited, list) or not all(isinstance(r, str) for r in cited):
        raise ValidationError(f"{source} must be a JSON list of text")
    default = next(iter(books)) if len(books) == 1 else None
    results = [{"ref": r, "state": knowledge.resolve_in(books, r, default)} for r in cited]
    inside = knowledge.cross_problems(books)
    lines = [f"{r['state'].upper():8} {r['ref']}" for r in results]
    lines += [f"ERROR {p.render()}" for p in inside]
    broken = [r["ref"] for r in results if r["state"] != knowledge.OK]
    lines.append(f"{len(results) - len(broken)} of {len(results)} ok; {len(inside)} broken inside")
    failed = broken + [p.where for p in inside]
    _report({"refs": results, "problems": [p.as_dict() for p in inside]}, "\n".join(lines), failed)
    if failed:
        raise ValidationError(f"{len(failed)} reference(s) do not resolve")


@app.command("skill")
def skill_command(
    where: WhereArg,
    out: Annotated[
        Path, typer.Option("--out", help="Where each skill's folder goes: <out>/<name>/SKILL.md.")
    ],
    name: Annotated[
        str | None, typer.Option("--name", help="Only this skill (book.toml [[skills]] name).")
    ] = None,
    for_audience: Annotated[
        str | None,
        typer.Option(
            "--audience",
            help="Only what this audience may see, for every skill; default each "
            "declaration's own audience (none: the whole section).",
        ),
    ] = None,
    lang: Annotated[
        str | None,
        typer.Option("--lang", help="The book's language (default) or a translation's."),
    ] = None,
    check_only: Annotated[
        bool,
        typer.Option(
            "--check",
            help="Write nothing: compare <out> with what would be written, and exit non-zero "
            "naming every differing, missing, extra or stale file.",
        ),
    ] = False,
) -> None:
    """The book's [[skills]] as agent skills (SKILL.md and references/), one folder each.
    A write replaces only folders bookkit generated, and removes those of these books no
    declaration produces any more; --check is the gate."""
    rendered = _skills(where, name, for_audience, lang)
    books = {r.book for r in rendered}
    prune = name is None
    if check_only:
        differences = skill.compare(out, rendered, books, prune=prune)
        lines = [f"DIFF {d}" for d in differences]
        lines.append(
            f"{len(rendered)} skill(s) in {out}: "
            + (f"{len(differences)} difference(s)" if differences else "up to date")
        )
        failed = [f"{out}"] if differences else []
        _report(
            {"out": str(out), "skills": [r.name for r in rendered], "differences": differences},
            "\n".join(lines),
            failed,
        )
        if differences:
            raise ValidationError(
                f"{len(differences)} difference(s) in {out}",
                detail="run `bookkit skill` without --check to write them",
            )
        return
    blocked = skill.refused(out, rendered)
    if blocked:
        raise ValidationError(
            f"refused: {', '.join(str(out / b) for b in blocked)} exists without the bookkit "
            "marker, so bookkit did not write it",
            detail="move it away, or give --out another folder",
        )
    written, removed = skill.write(out, rendered, books, prune=prune)
    get_output().result(
        {
            "out": str(out),
            "skills": [r.name for r in rendered],
            "written": [str(p) for p in written],
            "removed": [str(p) for p in removed],
        },
        human=f"wrote {len(rendered)} skill(s), {len(written)} file(s), to {out}"
        + (f"; removed {', '.join(p.name for p in removed)}" if removed else ""),
    )


def _skills(
    where: Path, name: str | None, for_audience: str | None, lang: str | None
) -> list[skill.Rendered]:
    """Every declared skill of a book or a library, rendered; refused before anything is
    written when a book fails its check, a name is taken twice or the one asked is missing."""
    rendered: list[skill.Rendered] = []
    owner: dict[str, str] = {}
    declared_any = False
    for _, path in _where(where)[0]:
        found = _book(path)
        if not found.meta.skills:
            continue
        declared_any = True
        report = rules.check(found)
        if not report.ok:
            raise BookProblems(found.meta.id, report.problems)
        for declared in found.meta.skills:
            if declared.name in owner:
                raise ValidationError(
                    f"skill {declared.name} is declared by {owner[declared.name]} and by "
                    f"{found.meta.id}",
                    detail="a skill's name is its folder: give each its own",
                )
            owner[declared.name] = found.meta.id
            if name is not None and declared.name != name:
                continue
            rendered.append(_render_skill(found, declared, for_audience, lang))
    if not declared_any:
        raise NotFoundError(
            f"no book under {where} declares a skill",
            detail="add a [[skills]] table to its book.toml: name, description, not_for, root",
        )
    if name is not None and not rendered:
        raise NotFoundError(f"no skill {name!r} in {where} (declared: {', '.join(sorted(owner))})")
    return rendered


def _render_skill(
    found: Book, declared: SkillDeclaration, for_audience: str | None, lang: str | None
) -> skill.Rendered:
    reader = for_audience or declared.audience
    with audience.view(found, reader) as shown:
        language = lang or shown.meta.language
        if language != shown.meta.language and language not in shown.translations:
            raise NotFoundError(
                f"{found.meta.id} has no language {language!r} (it has: "
                f"{', '.join([shown.meta.language, *sorted(shown.translations)])})"
            )
        if shown.text.node(declared.root) is None:
            raise Restricted(
                f"skill {declared.name}: its root {declared.root} is not for the audience {reader}",
                detail="export it for an audience that may see its root",
            )
        return skill.render(shown, declared, language)


@app.command("stale")
def stale_command(
    books: Annotated[list[Path], typer.Argument(help="One or more book directories.")],
    days: Annotated[int, typer.Option("--days", help="Older than this many days is stale.")],
    today: Annotated[
        str | None, typer.Option("--today", help="Count from this date (YYYY-MM-DD).")
    ] = None,
) -> None:
    """The facts (knowledge blocks, and matrix cells with a date of their own) checked more
    than --days days ago, oldest first, by locator. A report: `check` never fails on age.
    Exits non-zero when one is stale."""
    import datetime as dt

    try:
        now = dt.date.fromisoformat(today) if today else dt.date.today()
    except ValueError as exc:
        raise ValidationError(f"--today {today!r} is not YYYY-MM-DD") from exc
    if days < 0:
        raise ValidationError("--days is a whole number of days, 0 or more")
    rows = []
    for path in books:
        found = _book(path)
        rows += [{"book": found.meta.id, **f.as_dict()} for f in knowledge.stale(found, days, now)]
    lines = [
        f"STALE {r['checked']} {r['book']} {r['ref']} ({r['where']}) - {r['source']}" for r in rows
    ]
    lines.append(f"{len(rows)} fact(s) checked before {now - dt.timedelta(days=days)}")
    _report(
        {"stale": rows, "days": days, "today": now.isoformat()},
        "\n".join(lines),
        [r["ref"] for r in rows],
    )
    if rows:
        raise ValidationError(f"{len(rows)} fact(s) older than {days} days")


@app.command("entity")
def entity_command(
    where: WhereArg,
    kind: Annotated[str | None, typer.Option("--type", help="Only entities of this type.")] = None,
    ident: Annotated[str | None, typer.Option("--id", help="Only this entity (book:id).")] = None,
    for_audience: AudienceOpt = None,
) -> None:
    """Lookup by id, no ranking: the entities, their typed attributes and provenance."""
    books, named = _where(where)
    found = knowledge.lookup_entities(
        search.served(books, for_audience, None, named=named), kind, ident
    )
    lines = [
        f"{e['book']}:{e['id']} [{e['type']}] {e['name']} ({e['locator']}, checked {e['checked']})"
        for e in found["entities"]
    ]
    get_output().result(found, human="\n".join(lines) or "no such entity")


@app.command("facts")
def facts_command(
    where: WhereArg,
    entity: Annotated[str, typer.Argument(help="The entity's id (book:id across books).")],
    about: Annotated[
        str | None,
        typer.Option("--about", help="Only matrix facts about this type, or procedure or pointer."),
    ] = None,
    for_audience: AudienceOpt = None,
) -> None:
    """Everything the books say about one entity: its matrix cells (a cell not written is
    unknown), the procedures and pointers for it, each with locator and provenance."""
    books, named = _where(where)
    found = knowledge.lookup_facts(
        search.served(books, for_audience, None, named=named), entity, about
    )
    lines = [
        f"{c['matrix']}: {c['row']} x {c['column']} = {c['value']} (checked {c['checked']})"
        for c in found["cells"]
    ]
    lines += [f"{a['kind']} {a['id']}: {a['title']} ({a['locator']})" for a in found["applies"]]
    get_output().result(found, human="\n".join(lines) or f"nothing is said about {entity}")


@app.command()
def schema() -> None:
    """The bundle's JSON Schema, as shipped."""
    sys.stdout.write(json.dumps(bundle.schema(), ensure_ascii=False, indent=2) + "\n")


def _guarded(change: Callable[[bool], scaffold.Change], dry_run: bool, confirm: bool) -> None:
    planned = change(True)
    intent = WriteIntent(planned.summary, ", ".join(sorted(planned.files)), Consequence.REPOSITORY)
    done = change(False) if check_write(intent, dry_run=dry_run, confirmed=confirm) else planned
    get_output().result(done.as_dict(), human=("would " if done.dry_run else "") + done.summary)


@app.command("new-book")
def new_book(
    target: Annotated[Path, typer.Argument(help="The new book's directory.")],
    title: Annotated[str, typer.Option("--title", help="The book's title.")],
    language: Annotated[str, typer.Option("--language", help="Its language, e.g. en.")],
    chapter: Annotated[str, typer.Option("--chapter", help="The first chapter's title.")],
    book_id: Annotated[
        str | None, typer.Option("--id", help="Defaults to the directory name.")
    ] = None,
    level: Annotated[
        list[str] | None, typer.Option("--level", help="An exercise level. Repeatable.")
    ] = None,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """A new book that passes its check: book.toml, a first chapter, concept map, contents."""
    _guarded(
        lambda dry: scaffold.new_book(
            target,
            book_id=book_id or target.name,
            title=title,
            language=language,
            levels=list(level or []),
            chapter=chapter,
            dry_run=dry,
        ),
        dry_run,
        confirm,
    )


def _hints(given: list[str] | None) -> dict[str, str]:
    found = {}
    for item in given or []:
        lang, sep, text = item.partition("=")
        if not sep or not lang.strip():
            raise ValidationError(f"--hint {item!r}: expected LANG=TEXT")
        found[lang.strip()] = text
    return found


@app.command("add-section")
def add_section(
    book: BookArg,
    title: Annotated[str, typer.Option("--title", help="The heading's title.")],
    parent: Annotated[
        str, typer.Option("--parent", help="The parent's locator; none for a new chapter.")
    ] = "",
    body: Annotated[str, typer.Option("--body", help="Markdown under the heading.")] = "",
    hint: Annotated[
        list[str] | None, typer.Option("--hint", help="LANG=TEXT, for each hints file.")
    ] = None,
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """A heading with the next free number, as a new chapter or the last child of --parent."""
    hints = _hints(hint)
    _guarded(
        lambda dry: scaffold.add_section(
            book, title=title, parent=parent, body=body, hints=hints, dry_run=dry
        ),
        dry_run,
        confirm,
    )


def _mapping(source: str) -> dict[str, Any]:
    text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError) as exc:  # ValueError: an impossible date
        raise ValidationError(f"{source}: not YAML or JSON: {' '.join(str(exc).split())}") from exc
    if not isinstance(data, dict):
        raise ValidationError(f"{source}: expected a mapping of fields")
    return data


@app.command("add-exercise")
def add_exercise(
    book: BookArg,
    section: Annotated[str, typer.Option("--section", help="The section's locator.")],
    source: Annotated[
        str,
        typer.Option("--from", help="A YAML or JSON file of the exercise's fields; - reads stdin."),
    ],
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """An exercise at the end of a section, checked by the book's rules before it is written."""
    fields = _mapping(source)
    _guarded(
        lambda dry: scaffold.add_block(
            book, "exercise", section=section, fields=fields, dry_run=dry
        ),
        dry_run,
        confirm,
    )


@app.command("add-concept")
def add_concept(
    book: BookArg,
    concept: Annotated[str, typer.Option("--id", help="The concept's id.")],
    title: Annotated[str, typer.Option("--title", help="The concept's title.")],
    section: Annotated[list[str], typer.Option("--section", help="A locator. Repeatable.")],
    level: Annotated[str, typer.Option("--level", help="One of book.toml levels.")] = "",
    dry_run: DryRun = False,
    confirm: Confirm = False,
) -> None:
    """A concept in concept-map.json, with the sections that teach it."""
    _guarded(
        lambda dry: scaffold.add_concept(
            book, concept=concept, title=title, sections=list(section), level=level, dry_run=dry
        ),
        dry_run,
        confirm,
    )


@app.command()
def mcp(
    root: Annotated[
        Path | None, typer.Option("--root", help="The books root (else BOOKKIT_ROOT).")
    ] = None,
    library: Annotated[
        Path | None,
        typer.Option(
            "--library",
            help="Serve every book anywhere under this directory, each named by its id "
            "(instead of --root).",
        ),
    ] = None,
    for_audience: Annotated[
        str | None,
        typer.Option(
            "--audience",
            help="Serve only what this audience may see: every call is limited to it (or an "
            "audience it includes), and writes and checks are refused.",
        ),
    ] = None,
    referrals: Annotated[
        bool,
        typer.Option(
            "--referrals",
            help="With --audience: a hidden section or topic names whom the reader may ask "
            "(only audiences that include it or that it includes), instead of looking missing.",
        ),
    ] = False,
) -> None:
    """Serve the books under the root, or a library's, over MCP (stdio). Nothing outside it
    is written."""
    from bookkit import mcp_server

    if library is not None and root is not None:
        raise ValidationError("give --root or --library, not both")
    found = library.expanduser().resolve() if library is not None else config.books_root(root)
    if not found.is_dir():
        raise NotFoundError(
            f"the books {'library' if library else 'root'} {found} is not a directory"
        )
    if referrals and not for_audience:
        raise ValidationError("--referrals is for a server of one audience: give --audience")
    if library is not None:
        Library(found, nested=True).books()  # two books with one id: refused before serving
    mcp_server.serve(found, audience=for_audience, referrals=referrals, library=library is not None)


@config_app.command("show")
def config_show() -> None:
    """Every value in use and where it came from."""
    found = config.load()
    for warning in found.warnings:
        get_output().warn(warning)
    get_output().table(found.show())


@config_app.command("example")
def config_example() -> None:
    """A commented config.toml."""
    get_output().result({"example": config.PRODUCT.example()}, human=config.PRODUCT.example())


def main() -> None:
    from opscore.cli import run

    run(app)
