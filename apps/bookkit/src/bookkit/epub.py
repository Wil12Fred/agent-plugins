"""An EPUB 3 of a book, an HTML copy of it, and the checks every built EPUB must pass.

``build`` writes ``<out>/<id>.epub`` and ``<out>/html/<id>/`` (one XHTML file per chapter,
for other tools). Typed blocks are rendered as boxes in their section; an exercise's answer
and solution are collected under *Solutions* at the end of its chapter, linked both ways.

The build date is ``SOURCE_DATE_EPOCH`` when set, otherwise now: with it, two builds of the
same book are byte-identical.

``check`` reads a built EPUB back: the zip layout, the package (metadata, manifest, spine,
nav, NCX), every page well-formed with unique ids and resolving links, no near-empty page,
no skipped heading level, no Markdown left in the text, a style sheet that wraps code, and,
against the book, every heading anchor present and as many code blocks and tables.
"""

from __future__ import annotations

import html
import json
import os
import posixpath
import re
import shutil
import subprocess
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import yaml  # type: ignore[import-untyped]

from bookkit.book import (
    BOOK_ID,
    KINDS,
    SPOKEN,
    BlockType,
    Book,
    Level,
    Meta,
    Shape,
    chapter_files,
    read_meta,
    shaped,
    without_front_matter,
)
from bookkit.knowledge import source_text
from bookkit.markdown import inline, render_blocks, xhtml_name

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "contents": "Contents",
        "author": "Author",
        "built": "Built",
        "levels": "Levels",
        "objective": "Objective",
        "definition": "Definition",
        "theorem": "Theorem",
        "proof": "Proof",
        "example": "Example",
        "exercise": "Exercise",
        "mistake": "Common mistake",
        "lesson": "Lesson",
        "note": "Note",
        "solution": "Solution",
        "solutions": "Solutions",
        "answer": "Answer",
        "hint": "Hint",
        "wrong": "Wrong",
        "right": "Right",
        "why": "Why",
        "figure": "Figure",
        "matrix": "Table",
        "procedure": "Procedure",
        "preconditions": "Before you start",
        "steps": "Steps",
        "check": "Check",
        "result": "Result",
        "pointer": "Where to look",
        "how": "How",
        "source": "Source",
        "checked": "checked",
        "also": "Also called",
    },
    "es": {
        "contents": "Contenido",
        "author": "Autor",
        "built": "Generado",
        "levels": "Niveles",
        "objective": "Objetivo",
        "definition": "Definición",
        "theorem": "Teorema",
        "proof": "Demostración",
        "example": "Ejemplo",
        "exercise": "Ejercicio",
        "mistake": "Error común",
        "lesson": "Lección",
        "note": "Nota",
        "solution": "Solución",
        "solutions": "Soluciones",
        "answer": "Respuesta",
        "hint": "Pista",
        "wrong": "Incorrecto",
        "right": "Correcto",
        "why": "Por qué",
        "figure": "Figura",
        "matrix": "Tabla",
        "procedure": "Procedimiento",
        "preconditions": "Antes de empezar",
        "steps": "Pasos",
        "check": "Comprobación",
        "result": "Resultado",
        "pointer": "Dónde mirar",
        "how": "Cómo",
        "source": "Fuente",
        "checked": "comprobado",
        "also": "También llamado",
    },
}

CSS = """\
body { font-family: serif; line-height: 1.5; margin: 0 3%; }
h1 { font-size: 1.6em; margin-top: 1.2em; }
h2 { font-size: 1.3em; margin-top: 1.4em; border-bottom: 1px solid #ccc; }
h3 { font-size: 1.1em; margin-top: 1.2em; }
h4 { font-size: 1em; margin-top: 1em; }
h1, h2, h3, h4 { page-break-after: avoid; break-after: avoid; }
code, pre { font-family: monospace; }
code { font-size: 0.9em; background: #f2f2f2; padding: 0 0.15em; overflow-wrap: break-word; word-wrap: break-word; }
pre { white-space: pre-wrap; word-wrap: break-word; overflow-wrap: break-word; font-size: 0.82em;
      line-height: 1.35; background: #f4f4f4; border-left: 3px solid #bbb; padding: 0.5em 0.6em; margin: 0.8em 0; }
pre code { background: none; padding: 0; font-size: 1em; }
del { text-decoration: line-through; color: #a33; }
blockquote { margin: 0.8em 0; padding: 0.2em 0.8em; border-left: 3px solid #999; color: #333; }
.table-wrap { overflow-x: auto; margin: 0.8em 0; }
table { border-collapse: collapse; font-size: 0.9em; }
th, td { border: 1px solid #bbb; padding: 0.25em 0.45em; vertical-align: top; text-align: left;
         overflow-wrap: break-word; word-wrap: break-word; }
th { background: #eee; }
td code, th code { font-size: 0.95em; }
hr { border: 0; border-top: 1px solid #ccc; margin: 1.5em 0; }
nav ol { list-style: none; padding-left: 1em; }
.titlepage { text-align: center; margin-top: 25%; }
.titlepage h1 { font-size: 2em; border: 0; }
.titlepage .subtitle { font-style: italic; margin: 1em 0 2em; }
.mention { font-style: italic; }
"""  # noqa: E501 - the style sheet is shipped as written
BLOCK_CSS = """\
.block { margin: 1em 0; padding: 0.4em 0.8em; border: 1px solid #bbb; border-radius: 4px; }
.block .label { font-weight: bold; margin-top: 0; }
.solutions .solution { margin: 0.8em 0; }
"""


@dataclass
class Built:
    epub: Path
    html: Path
    pages: int
    problems: list[str]
    stats: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "epub": str(self.epub),
            "html": str(self.html),
            "bytes": self.epub.stat().st_size,
            "pages": self.pages,
            "ok": not self.problems,
            "problems": self.problems,
            "stats": self.stats,
        }


def build_date() -> datetime:
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if epoch.isdigit():
        return datetime.fromtimestamp(int(epoch), UTC)
    return datetime.now(UTC)


def xhtml_page(title: str, body: str, lang: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'lang="{lang}" xml:lang="{lang}">\n'
        f'<head><meta charset="utf-8"/><title>{html.escape(title)}</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f"<body>\n{body}\n</body>\n</html>\n"
    )


def indented_code(lines: list[str], info: str = "") -> list[str]:
    """A typed block's text may hold code indented by four spaces after a blank line (a YAML
    block scalar is awkward with fences inside); it becomes a fenced block here."""
    out: list[str] = []
    k = 0
    fenced = ""
    while k < len(lines):
        line = lines[k]
        opened = re.match(r"^\s*(`{3,})", line)
        if fenced or opened:
            if fenced and re.match(rf"^\s*{fenced}`*\s*$", line):
                fenced = ""
            elif not fenced and opened:
                fenced = opened.group(1)
            out.append(line)
            k += 1
            continue
        if line.startswith("    ") and (not out or not out[-1].strip()):
            code: list[str] = []
            while k < len(lines) and (lines[k].startswith("    ") or not lines[k].strip()):
                code.append(lines[k][4:])
                k += 1
            while code and not code[-1].strip():
                code.pop()
            runs = [len(r) for c in code for r in re.findall(r"`+", c)]
            fence = "`" * max(3, 1 + max(runs, default=0))  # longer than any run inside
            out += [fence + info, *code, fence, ""]
            continue
        out.append(line)
        k += 1
    return out


def _unspoken(kind: str, body: list[str]) -> str | None:
    """A spoken block inside a typed block's text is for the voice only."""
    return "" if kind == SPOKEN else None


def _literal(value: Any) -> str:
    """An accepted answer as written: text as it is, data (a declared type's) as JSON."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _shown(value: Any) -> str:
    """A value as text: a list by commas, an object as ``key: value; ...``, a bool as the
    book writes it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_shown(v)}" for k, v in value.items())
    if isinstance(value, list):
        return (" | " if any(isinstance(v, dict) for v in value) else ", ").join(
            _shown(v) for v in value
        )
    return str(value)


def _cell(cell: Any) -> Any:
    return cell.get("value") if isinstance(cell, dict) else cell


class _Blocks:
    """Renders the typed blocks of one chapter and keeps its solutions for the end."""

    def __init__(
        self,
        chapter: int,
        labels: dict[str, str],
        types: dict[str, BlockType] | None = None,
        shapes: dict[str, Shape] | None = None,
    ) -> None:
        self.chapter = chapter
        self.labels = labels
        self.types = types or {}
        self.shapes = shapes or {}
        """The book's ``[[shapes]]``: a declared kind's objects are listed by their fields."""
        self.exercises = 0
        self.solutions: list[str] = []

    def __call__(self, kind: str, body: list[str]) -> str | None:
        if kind == SPOKEN:
            return ""  # for the voice only
        if kind not in KINDS and kind not in self.types:
            return None
        try:
            data = yaml.safe_load("\n".join(body))
        except (yaml.YAMLError, ValueError):  # ValueError: an impossible date
            return None
        if not isinstance(data, dict):
            return None
        if kind in self.types:
            return self._declared(self.types[kind], data, f"b-{data.get('id', '')}")
        render: Callable[[dict[str, Any], str], str] = getattr(self, f"_{kind}")
        return render(data, f"b-{data.get('id', '')}")

    def _md(self, value: Any) -> str:
        if not value:
            return ""
        return render_blocks(indented_code(str(value).splitlines()), typed=_unspoken)

    def _box(self, kind: str, ident: str, label: str, body: str) -> str:
        return (
            f'<div class="block {kind}" id="{html.escape(ident)}">'
            f'<p class="label">{label}</p>\n{body}</div>'
        )

    def _figure_line(self, figure: dict[str, Any]) -> str:
        """A figure the EPUB cannot draw, by its words: its caption, else its alt, else its kind."""
        shown = figure.get("caption") or figure.get("alt") or figure.get("kind", "")
        return f'<p class="figure"><em>{self.labels["figure"]}:</em> {inline(str(shown))}</p>'

    def _figure(self, data: dict[str, Any], ident: str) -> str:
        figure = data.get("figure")
        line = self._figure_line(figure if isinstance(figure, dict) else {})
        return line.replace("<p ", f'<p id="{html.escape(ident)}" ', 1)

    def _definition(self, data: dict[str, Any], ident: str) -> str:
        label = f"{self.labels['definition']}: {inline(str(data.get('term', '')))}"
        return self._box("definition", ident, label, self._md(data.get("text")))

    def _theorem(self, data: dict[str, Any], ident: str) -> str:
        label = self.labels["theorem"]
        if data.get("name"):
            label += f" ({inline(str(data['name']))})"
        body = self._md(data.get("statement"))
        if data.get("proof"):
            body += f'\n<p class="label"><em>{self.labels["proof"]}.</em></p>\n'
            body += self._md(data["proof"])
        return self._box("theorem", ident, label, body)

    def _example(self, data: dict[str, Any], ident: str) -> str:
        body = self._md(data.get("problem"))
        body += f'\n<p class="label">{self.labels["solution"]}</p>\n'
        body += self._md(data.get("solution"))
        return self._box("example", ident, self.labels["example"], body)

    def _given(self, data: dict[str, Any]) -> str:
        """Where a knowledge block's facts come from, and when they were measured."""
        return (
            f'\n<p class="source"><em>{self.labels["source"]}:</em> '
            f"{inline(source_text(data.get('source')))} ({self.labels['checked']} "
            f"{html.escape(str(data.get('checked', '')))})</p>"
        )

    def _entity(self, data: dict[str, Any], ident: str) -> str:
        body = self._md(data.get("text"))
        aliases = data.get("aliases") or []
        if aliases:
            shown = ", ".join(inline(str(a)) for a in aliases)
            body += f"\n<p><em>{self.labels['also']}:</em> {shown}</p>"
        attrs = data.get("attrs") or {}
        if isinstance(attrs, dict) and attrs:
            rows = "\n".join(
                f"<tr><th>{html.escape(str(k))}</th><td>{inline(_shown(v))}</td></tr>"
                for k, v in attrs.items()
            )
            body += f'\n<table class="attrs">\n{rows}\n</table>'
        return self._box(
            "entity", ident, inline(str(data.get("name", ""))), body + self._given(data)
        )

    def _matrix(self, data: dict[str, Any], ident: str) -> str:
        cells = data.get("cells") or {}
        columns = list(
            dict.fromkeys(c for line in cells.values() if isinstance(line, dict) for c in line)
        )
        head = "".join(f"<th>{html.escape(str(c))}</th>" for c in columns)
        rows = []
        for row, line in cells.items():
            line = line if isinstance(line, dict) else {}
            shown = "".join(
                f"<td>{html.escape(str(_cell(line[c])) if c in line else '')}</td>" for c in columns
            )
            rows.append(f"<tr><th>{html.escape(str(row))}</th>{shown}</tr>")
        body = (
            f'<table class="matrix">\n<tr><th></th>{head}</tr>\n' + "\n".join(rows) + "\n</table>"
        )
        notes = data.get("notes") or {}
        if isinstance(notes, dict) and notes:
            items = "\n".join(
                f"<li>{html.escape(str(k))}: {inline(str(v))}</li>" for k, v in notes.items()
            )
            body += f"\n<ul>\n{items}\n</ul>"
        label = self.labels["matrix"]
        if data.get("title"):
            label += f": {inline(str(data['title']))}"
        return self._box("matrix", ident, label, body + self._given(data))

    def _procedure(self, data: dict[str, Any], ident: str) -> str:
        body = ""
        before = [i for i in data.get("preconditions") or [] if isinstance(i, dict)]
        if before:
            items = "\n".join(
                f'<li id="{html.escape(ident)}-{html.escape(str(i.get("id", "")))}">'
                f"{inline(str(i.get('text', '')))}</li>"
                for i in before
            )
            body += f'<p class="label">{self.labels["preconditions"]}</p>\n<ul>\n{items}\n</ul>\n'
        steps = []
        for item in data.get("steps") or []:
            if not isinstance(item, dict):
                continue
            check = (
                f" <em>{self.labels['check']}:</em> {inline(str(item['check']))}"
                if item.get("check")
                else ""
            )
            steps.append(
                f'<li id="{html.escape(ident)}-{html.escape(str(item.get("id", "")))}">'
                f"{inline(str(item.get('text', '')))}{check}</li>"
            )
        body += (
            f'<p class="label">{self.labels["steps"]}</p>\n<ol>\n' + "\n".join(steps) + "\n</ol>"
        )
        if data.get("result"):
            body += f'\n<p class="label">{self.labels["result"]}</p>\n{self._md(data["result"])}'
        label = f"{self.labels['procedure']}: {inline(str(data.get('title', '')))}"
        return self._box("procedure", ident, label, body + self._given(data))

    def _pointer(self, data: dict[str, Any], ident: str) -> str:
        look = data["look"] if isinstance(data.get("look"), dict) else {}
        body = self._md(data.get("question"))
        body += (
            f"\n<p><em>{html.escape(str(look.get('kind', '')))}:</em> "
            f"<code>{html.escape(str(look.get('name', '')), quote=False)}</code></p>"
        )
        if data.get("how"):
            body += f'\n<p class="label">{self.labels["how"]}</p>\n{self._md(data["how"])}'
        return self._box("pointer", ident, self.labels["pointer"], body + self._given(data))

    def _declared(self, kind: BlockType, data: dict[str, Any], ident: str) -> str:
        """A kind the book declares: its title, then each text field under its name."""
        shown: list[str] = []
        for name, spec in kind.fields.items():
            value = data.get(name)
            if spec == "text" and isinstance(value, str):
                shown.append(f'<p class="label">{html.escape(name)}</p>\n{self._md(value)}')
            elif shaped(spec) in self.shapes and value is not None:
                shown.append(
                    f'<p class="label">{html.escape(name)}</p>\n{self._objects(spec, value)}'
                )
        body = "\n".join(shown)
        return self._box(html.escape(kind.id), ident, html.escape(kind.title or kind.id), body)

    def _objects(self, spec: str, value: Any) -> str:
        """A shaped field's objects, one list item each: every field it has, by name."""
        form = self.shapes[shaped(spec) or ""]
        items = value if spec.startswith("list:") and isinstance(value, list) else [value]
        rows = []
        for item in items:
            if not isinstance(item, dict):
                continue
            cells = [
                f"<em>{html.escape(n)}</em>: "
                + (
                    inline(item[n])
                    if form.fields[n] == "text"
                    else ("true" if item[n] else "false")
                    if isinstance(item[n], bool)
                    else html.escape(_shown(item[n]))
                )
                for n in form.fields
                if n in item
            ]
            rows.append(f"<li>{'; '.join(cells)}</li>")
        return f"<ul>{''.join(rows)}</ul>"

    def _lesson(self, data: dict[str, Any], ident: str) -> str:
        """What the section teaches, and its parts in order, each under its title; the
        blocks it names follow in the section."""
        body = self._md(data.get("objective"))
        parts = data.get("parts")
        for part in parts if isinstance(parts, list) else []:
            if isinstance(part, dict) and isinstance(part.get("title"), str):
                body += (
                    f'\n<p class="label">{inline(part["title"])}</p>\n{self._md(part.get("text"))}'
                )
        return self._box("lesson", ident, self.labels["lesson"], body)

    def _mistake(self, data: dict[str, Any], ident: str) -> str:
        parts = []
        for name in ("wrong", "right", "why"):
            parts.append(f'<p class="label">{self.labels[name]}</p>\n{self._md(data.get(name))}')
        more = data.get("more")
        for pair in more if isinstance(more, list) else []:
            for name in ("wrong", "right", "note") if isinstance(pair, dict) else ():
                if pair.get(name):
                    label = self.labels[name]
                    parts.append(f'<p class="label">{label}</p>\n{self._md(pair[name])}')
        return self._box("mistake", ident, self.labels["mistake"], "\n".join(parts))

    def _exercise(self, data: dict[str, Any], ident: str) -> str:
        self.exercises += 1
        number = f"{self.chapter}.{self.exercises}"
        label = f"{self.labels['exercise']} {number}"
        body = self._md(data.get("prompt"))
        options = data.get("options") or []
        if isinstance(options, list) and options:
            items = "\n".join(
                f"<li>({html.escape(str(o.get('id', '')))}) {inline(str(o.get('text', '')))}</li>"
                for o in options
                if isinstance(o, dict)
            )
            body += f'\n<ul class="options">\n{items}\n</ul>'
        figure = data.get("figure")
        if isinstance(figure, dict):
            body += "\n" + self._figure_line(figure)
        if data.get("hint"):
            body += (
                f'\n<p class="label"><em>{self.labels["hint"]}</em></p>\n{self._md(data["hint"])}'
            )
        solution = f"sol-{data.get('id', '')}"
        body += f'\n<p><a href="#{html.escape(solution)}">{self.labels["solution"]}</a></p>'
        answer = data.get("answer")
        accepted = answer if isinstance(answer, list) else [answer]
        if data.get("type") in ("choice", "multi-choice"):
            shown = ", ".join(f"({html.escape(str(a))})" for a in accepted)
        else:  # accepted text is literal: shown as written, never read as Markdown
            shown = " / ".join(
                f"<code>{html.escape(_literal(a), quote=False)}</code>" for a in accepted
            )
        self.solutions.append(
            f'<div class="solution" id="{html.escape(solution)}">'
            f'<p class="label"><a href="#{html.escape(ident)}">{label}</a></p>\n'
            f"<p><em>{self.labels['answer']}:</em> {shown}</p>\n"
            f"{self._md(data.get('solution'))}{self._exercise_source(data)}</div>"
        )
        return self._box("exercise", ident, label, body)

    def _exercise_source(self, data: dict[str, Any]) -> str:
        """An exercise's ``source``, under its solution; nothing for one written for the book."""
        source = data.get("source")
        if not isinstance(source, str) or not source.strip():
            return ""
        return f'\n<p class="source"><em>{self.labels["source"]}:</em> {inline(source.strip())}</p>'

    def tail(self) -> str:
        if not self.solutions:
            return ""
        return (
            f'\n<section class="solutions" id="solutions">'
            f"<h2>{html.escape(self.labels['solutions'])}</h2>\n"
            + "\n".join(self.solutions)
            + "</section>"
        )


def _levels(levels: tuple[Level, ...], labels: dict[str, str]) -> str:
    """The levels ``book.toml`` describes, on the title page: each one's title (its id when
    it has none), objective and description."""
    shown = [v for v in levels if v.objective or v.description or v.title]
    if not shown:
        return ""
    items = "".join(
        f"<li><strong>{html.escape(v.title or v.id)}</strong>"
        + (
            f"<p><em>{labels['objective']}:</em> {html.escape(v.objective)}</p>"
            if v.objective
            else ""
        )
        + (f"<p>{html.escape(v.description)}</p>" if v.description else "")
        + "</li>"
        for v in shown
    )
    return f'<section class="levels"><h2>{labels["levels"]}</h2><ul>{items}</ul></section>'


def build(book: Book, out: Path) -> Built:
    """Write the EPUB and the HTML copy of ``book`` under ``out``, then check the EPUB."""
    meta = book.meta
    lang, title = meta.language, meta.title
    labels = LABELS.get(lang, LABELS["en"])
    book_uid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, meta.id)}"
    chapters = chapter_files(book.path)
    if not chapters:
        raise ValueError(f"no chapters in {book.path}")
    now = build_date()
    css = CSS + (BLOCK_CSS if book.blocks else "")
    pages: dict[str, str] = {}
    author = f"<p>{html.escape(meta.author)}</p>" if meta.author else ""
    subtitle = (
        f'<p class="subtitle">{html.escape(meta.description)}</p>' if meta.description else ""
    )
    pages["titlepage.xhtml"] = xhtml_page(
        title,
        '<section class="titlepage" epub:type="titlepage">'
        f"<h1>{html.escape(title)}</h1>{subtitle}{author}{_levels(meta.level_texts, labels)}"
        f"<p><small>{labels['built']} {now:%Y-%m-%d}</small></p></section>",
        lang,
    )

    toc: list[tuple[str, str, list[tuple[str, str]]]] = []
    for path in chapters:
        headings: list[tuple[int, str, str]] = []
        blocks = _Blocks(
            int(path.name[:2]),
            labels,
            {t.id: t for t in book.meta.block_types},
            {s.id: s for s in book.meta.shapes},
        )
        shown = without_front_matter(path.read_text(encoding="utf-8"))
        body = render_blocks(shown.splitlines(), headings, blocks)
        body += blocks.tail()
        name = xhtml_name(path.name)
        h1 = next((h for h in headings if h[0] == 1), None)
        chapter_title = h1[2] if h1 else path.stem
        pages[name] = xhtml_page(chapter_title, body, lang)
        toc.append((name, chapter_title, [(hid, t) for lvl, hid, t in headings if lvl == 2]))

    pages["nav.xhtml"] = _nav(toc, title, labels, lang)
    ncx = _ncx(toc, title, book_uid, lang)
    opf = _opf(toc, meta, book_uid, now)
    container = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>\n'
    )

    if not BOOK_ID.match(meta.id):
        raise ValueError(f"book id {meta.id!r} is not lowercase letters, digits and -")
    html_dir = _inside(out / "html", out / "html" / meta.id)
    epub = _inside(out, out / f"{meta.id}.epub")
    if html_dir.exists():
        shutil.rmtree(html_dir)
    html_dir.mkdir(parents=True)
    for name, page in pages.items():
        (html_dir / name).write_text(page, encoding="utf-8")
    (html_dir / "style.css").write_text(css, encoding="utf-8")

    stamp = now.timetuple()[:6]
    with zipfile.ZipFile(epub, "w") as z:
        z.writestr(
            zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED
        )
        entries = {
            "META-INF/container.xml": container,
            "OEBPS/content.opf": opf,
            "OEBPS/toc.ncx": ncx,
            "OEBPS/style.css": css,
        }
        entries.update({f"OEBPS/{name}": page for name, page in pages.items()})
        for name, data in entries.items():
            z.writestr(
                zipfile.ZipInfo(name, date_time=stamp), data, compress_type=zipfile.ZIP_DEFLATED
            )
    problems, stats = check(epub, book)
    return Built(epub, html_dir, stats["pages"], problems, stats)


def _inside(out: Path, target: Path) -> Path:
    """``target``, when it resolves inside ``out``; the build removes and writes only there."""
    root = out.resolve()
    resolved = target.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError(f"{target} is outside the output folder {out}")
    return target


def _nav(
    toc: list[tuple[str, str, list[tuple[str, str]]]], title: str, labels: dict[str, str], lang: str
) -> str:
    items = []
    for name, chapter_title, sections in toc:
        sub = "".join(
            f'<li><a href="{name}#{hid}">{html.escape(t)}</a></li>' for hid, t in sections
        )
        items.append(
            f'<li><a href="{name}">{html.escape(chapter_title)}</a>'
            + (f"<ol>{sub}</ol>" if sub else "")
            + "</li>"
        )
    return xhtml_page(
        labels["contents"],
        f'<nav epub:type="toc" id="toc"><h1>{html.escape(labels["contents"])}</h1>'
        f"<ol>{''.join(items)}</ol></nav>"
        '<nav epub:type="landmarks" id="landmarks" hidden="hidden"><ol>'
        f'<li><a epub:type="titlepage" href="titlepage.xhtml">{html.escape(title)}</a></li>'
        f'<li><a epub:type="toc" href="nav.xhtml">{html.escape(labels["contents"])}</a></li>'
        f'<li><a epub:type="bodymatter" href="{toc[0][0]}">{html.escape(toc[0][1])}</a></li>'
        "</ol></nav>",
        lang,
    )


def _ncx(
    toc: list[tuple[str, str, list[tuple[str, str]]]], title: str, book_uid: str, lang: str
) -> str:
    play = 0
    points = []
    for name, chapter_title, sections in toc:
        play += 1
        own = play
        sub = []
        for hid, t in sections:
            play += 1
            sub.append(
                f'<navPoint id="np{play}" playOrder="{play}"><navLabel><text>{html.escape(t)}'
                f'</text></navLabel><content src="{name}#{hid}"/></navPoint>'
            )
        points.append(
            f'<navPoint id="np{own}" playOrder="{own}"><navLabel><text>'
            f"{html.escape(chapter_title)}</text></navLabel>"
            f'<content src="{name}"/>{"".join(sub)}</navPoint>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="{lang}">'
        f'<head><meta name="dtb:uid" content="{book_uid}"/><meta name="dtb:depth" content="2"/>'
        '<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/>'
        f"</head><docTitle><text>{html.escape(title)}</text></docTitle>"
        f"<navMap>{''.join(points)}</navMap></ncx>\n"
    )


def _opf(
    toc: list[tuple[str, str, list[tuple[str, str]]]], meta: Meta, book_uid: str, now: datetime
) -> str:
    manifest = [
        '<item id="titlepage" href="titlepage.xhtml" media-type="application/xhtml+xml"/>',
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
    ]
    spine = ['<itemref idref="titlepage"/>', '<itemref idref="nav"/>']
    for k, (name, _t, _s) in enumerate(toc, 1):
        manifest.append(f'<item id="c{k:02d}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{k:02d}"/>')
    description = (
        f"<dc:description>{html.escape(meta.description)}</dc:description>"
        if meta.description
        else ""
    )
    creator = f"<dc:creator>{html.escape(meta.author)}</dc:creator>" if meta.author else ""
    lang = meta.language
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        f'unique-identifier="bookid" xml:lang="{lang}">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="bookid">{book_uid}</dc:identifier>'
        f"<dc:title>{html.escape(meta.title)}</dc:title>"
        f"<dc:language>{lang}</dc:language>{creator}{description}"
        f"<dc:date>{now:%Y-%m-%d}</dc:date>"
        f'<meta property="dcterms:modified">{now:%Y-%m-%dT%H:%M:%SZ}</meta></metadata>'
        f'<manifest>{"".join(manifest)}</manifest><spine toc="ncx">{"".join(spine)}</spine>'
        '<guide><reference type="toc" title="Contents" href="nav.xhtml"/></guide></package>\n'
    )


# --------------------------------------------------------------------------- the checks

NS = {
    "x": "http://www.w3.org/1999/xhtml",
    "o": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "n": "http://www.daisy.org/z3986/2005/ncx/",
    "epub": "http://www.idpf.org/2007/ops",
}
X = "{" + NS["x"] + "}"
MIN_TEXT = 200
"""Characters: a chapter page with less is near-empty."""

LEFTOVERS = [
    # `__` is not checked: a book never uses underscore emphasis, and `__global__` is a name.
    (re.compile(r"\*\*"), "bold markers"),
    (re.compile(r"(?<![\w*])\*[^\s*][^*]*?[^\s*\\]\*(?![\w*])"), "single-star emphasis"),
    (re.compile(r"`"), "backtick"),
    (re.compile(r"\]\("), "Markdown link"),
    (re.compile(r"\|\s*:?-{3,}"), "table rule"),
    (re.compile(r"(^|\n)\s*#{1,6}\s"), "heading hashes"),
    (re.compile(r"\\[*_|`#\[\]<>]"), "backslash escape"),
    (
        re.compile(
            r"\$[^$\s][^$]*\\[a-zA-Z]+[^$]*\$|\\(frac|sqrt|sum|mathbf|cdot|alpha|sigma|mu)\b"
        ),
        "LaTeX",
    ),
    (re.compile(r"<https?://"), "raw autolink"),
    (re.compile(r"&(amp|lt|gt|quot|nbsp|#\d+);"), "entity shown as text"),
]


def _text_outside_code(el: ElementTree.Element) -> str:
    parts: list[str] = []

    def walk(e: ElementTree.Element) -> None:
        if e.tag in (X + "pre", X + "code"):
            if e.tail:
                parts.append(e.tail)
            return
        if e.text:
            parts.append(e.text)
        for child in e:
            walk(child)
        if e.tail:
            parts.append(e.tail)

    if el.text:
        parts.append(el.text)
    for child in el:
        walk(child)
    return "".join(parts)


def source_counts(book: Path) -> tuple[set[str], int, int]:
    """Anchors, fenced code blocks (typed and spoken blocks are not code) and tables in the
    chapters."""
    anchors: set[str] = set()
    fences = tables = 0
    kinds = read_meta(book, []).kinds
    sep = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
    for path in chapter_files(book):
        ticks = ""
        lines = without_front_matter(path.read_text(encoding="utf-8")).splitlines()
        for k, line in enumerate(lines):
            if ticks:
                if re.match(rf"^\s*{ticks}`*\s*$", line):
                    ticks = ""
                continue
            opened = re.match(r"^\s*(`{3,})\s*([\w+-]*)", line)
            if opened:
                ticks = opened.group(1)
                fences += opened.group(2) not in (*kinds, SPOKEN)
                continue
            anchors.update("s" + a for a in re.findall(r'<a id="([^"]+)"></a>', line))
            if line.strip().startswith("|") and k + 1 < len(lines) and sep.match(lines[k + 1]):
                tables += 1
    return anchors, fences, tables


def check(epub: Path, book: Book | None = None) -> tuple[list[str], dict[str, int]]:
    """Every problem with a built EPUB; ``book`` adds the checks against its source."""
    problems: list[str] = []
    stats = {"pages": 0, "pre": 0, "table": 0, "links": 0}
    try:
        z = zipfile.ZipFile(epub)
    except zipfile.BadZipFile as exc:
        return [f"not a zip file: {exc}"], stats
    with z:
        _check_zip(z, book, problems, stats)
    return problems, stats


def _check_zip(
    z: zipfile.ZipFile, book: Book | None, problems: list[str], stats: dict[str, int]
) -> None:
    infos = z.infolist()
    if not infos or infos[0].filename != "mimetype" or infos[0].compress_type != zipfile.ZIP_STORED:
        problems.append("mimetype is not the first, stored entry")
    elif z.read("mimetype") != b"application/epub+zip":
        problems.append("mimetype content is wrong")
    names = set(z.namelist())

    parsed: dict[str, ElementTree.Element] = {}
    for name in sorted(names):
        if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
            try:
                parsed[name] = ElementTree.fromstring(z.read(name))
            except ElementTree.ParseError as exc:
                problems.append(f"{name}: not well-formed: {exc}")
        if name.endswith((".xhtml", ".css", ".opf", ".ncx")):
            try:
                z.read(name).decode("utf-8")
            except UnicodeDecodeError:
                problems.append(f"{name}: not UTF-8")

    container = parsed.get("META-INF/container.xml")
    rootfile = container.find(".//c:rootfile", NS) if container is not None else None
    opf_name = rootfile.get("full-path", "") if rootfile is not None else ""
    if opf_name not in parsed:
        problems.append("container.xml does not point at a package document")
        return
    opf = parsed[opf_name]

    def resolve(frm: str, href: str) -> str:
        return posixpath.normpath(posixpath.join(posixpath.dirname(frm), href))

    lang = (opf.findtext(".//dc:language", default="", namespaces=NS) or "").strip()
    for name in ("identifier", "title", "language"):
        if not (opf.findtext(f".//dc:{name}", default="", namespaces=NS) or "").strip():
            problems.append(f"package: dc:{name} is missing or empty")
    uid = opf.get("unique-identifier")
    if not any(e.get("id") == uid for e in opf.iter("{" + NS["dc"] + "}identifier")):
        problems.append("package: unique-identifier does not name a dc:identifier")
    if not any(m.get("property") == "dcterms:modified" for m in opf.iter("{" + NS["o"] + "}meta")):
        problems.append("package: dcterms:modified is missing")
    if book is not None and lang != book.meta.language:
        problems.append(f"package: dc:language is {lang!r}, the book is {book.meta.language!r}")

    items = {i.get("id", ""): i for i in opf.findall(".//o:manifest/o:item", NS)}
    listed = {resolve(opf_name, i.get("href", "")) for i in items.values()}
    content = {
        n for n in names if n not in ("mimetype", opf_name) and not n.startswith("META-INF/")
    }
    for missing in sorted(listed - names):
        problems.append(f"manifest: {missing} is listed but not in the zip")
    for extra in sorted(content - listed):
        problems.append(f"manifest: {extra} is in the zip but not listed")
    navs = [i for i in items.values() if "nav" in (i.get("properties") or "").split()]
    if len(navs) != 1:
        problems.append(f'manifest: {len(navs)} items carry properties="nav" (need 1)')
    spine = opf.find(".//o:spine", NS)
    spine_files: list[str] = []
    for ref in spine.findall("o:itemref", NS) if spine is not None else []:
        item = items.get(ref.get("idref", ""))
        if item is None:
            problems.append(f"spine: itemref {ref.get('idref')} names no manifest item")
        else:
            spine_files.append(resolve(opf_name, item.get("href", "")))
    if not spine_files:
        problems.append("spine is empty")
    toc_id = spine.get("toc") if spine is not None else None
    if toc_id and toc_id not in items:
        problems.append("spine: toc attribute names no manifest item")

    ids: dict[str, set[str]] = {}
    for name, root in parsed.items():
        if not name.endswith(".xhtml"):
            continue
        seen: set[str] = set()
        for e in root.iter():
            i = e.get("id")
            if i is None:
                continue
            if i in seen:
                problems.append(f"{name}: duplicate id {i}")
            seen.add(i)
        ids[name] = seen

    nav_name = resolve(opf_name, navs[0].get("href", "")) if navs else ""
    for name, root in parsed.items():
        if name.endswith(".xhtml"):
            _check_page(
                name, root, lang, nav_name, spine_files, names, ids, resolve, problems, stats
            )

    if navs:
        nav = parsed.get(nav_name)
        if nav is None or not any(
            e.get("{" + NS["epub"] + "}type") == "toc" for e in nav.iter(X + "nav")
        ):
            problems.append(f'{nav_name}: no <nav epub:type="toc">')
    ncx_item = items.get(toc_id) if toc_id else None
    if ncx_item is not None:
        ncx_name = resolve(opf_name, ncx_item.get("href", ""))
        ncx = parsed.get(ncx_name)
        if ncx is not None:
            for content_el in ncx.iter("{" + NS["n"] + "}content"):
                src = content_el.get("src", "")
                file_part, _, frag = src.partition("#")
                target = resolve(ncx_name, file_part)
                if target not in names or (frag and frag not in ids.get(target, set())):
                    problems.append(f"{ncx_name}: target {src} does not resolve")
            orders = [int(p.get("playOrder", "0")) for p in ncx.iter("{" + NS["n"] + "}navPoint")]
            if orders and sorted(orders) != list(range(1, len(orders) + 1)):
                problems.append(f"{ncx_name}: playOrder is not 1..n")

    css = "".join(z.read(n).decode("utf-8", "replace") for n in names if n.endswith(".css"))
    pre_rule = re.search(r"(^|\})\s*pre\s*\{([^}]*)\}", css)
    if not pre_rule or "pre-wrap" not in pre_rule.group(2):
        problems.append("style sheet: pre does not wrap long lines (white-space: pre-wrap)")

    if book is not None:
        anchors, pre, tables = source_counts(book.path)
        all_ids = set().union(*ids.values()) if ids else set()
        lost = sorted(anchors - all_ids)
        if lost:
            problems.append(f"source: {len(lost)} heading anchors have no id, e.g. {lost[:3]}")
        for kind, count in (("pre", pre), ("table", tables)):
            if count != stats[kind]:
                problems.append(
                    f"source: {count} {kind} blocks in Markdown, {stats[kind]} in the EPUB"
                )


def _check_page(
    name: str,
    root: ElementTree.Element,
    lang: str,
    nav_name: str,
    spine_files: list[str],
    names: set[str],
    ids: dict[str, set[str]],
    resolve: Any,
    problems: list[str],
    stats: dict[str, int],
) -> None:
    stats["pages"] += 1
    page_lang = root.get("{http://www.w3.org/XML/1998/namespace}lang") or root.get("lang")
    if lang and page_lang != lang:
        problems.append(f"{name}: lang is {page_lang!r}, package says {lang!r}")
    body = root.find("x:body", NS)
    if body is None:
        problems.append(f"{name}: no body")
        return
    text = "".join(body.itertext()).strip()
    if (
        name in spine_files
        and name != nav_name
        and len(text) < MIN_TEXT
        and "titlepage" not in name
    ):
        problems.append(f"{name}: near-empty page ({len(text)} characters)")
    last = 0
    for e in body.iter():
        m = re.fullmatch(r"\{.*\}h([1-6])", e.tag)
        if m:
            level = int(m.group(1))
            if last and level > last + 1:
                problems.append(
                    f"{name}: heading h{level} follows h{last} ({''.join(e.itertext())[:50]!r})"
                )
            last = level
    stats["pre"] += len(_outside_blocks(body, X + "pre"))
    stats["table"] += len(_outside_blocks(body, X + "table"))
    prose = _text_outside_code(body)
    for rx, label in LEFTOVERS:
        for m in rx.finditer(prose):
            s = max(0, m.start() - 30)
            problems.append(f"{name}: {label} left in text: {prose[s : m.end() + 30]!r}")
            break
    for code in list(body.iter(X + "code")) + list(body.iter(X + "pre")):
        t = "".join(code.itertext())
        if re.search(r"&(amp|lt|gt|quot|nbsp);", t):
            problems.append(f"{name}: entity shown as text in code: {t[:60]!r}")
            break
    for a in root.iter(X + "a"):
        href = a.get("href")
        if not href or re.match(r"^[a-z][a-z0-9+.-]*:", href):
            continue
        stats["links"] += 1
        file_part, _, frag = href.partition("#")
        target = resolve(name, file_part) if file_part else name
        if target not in names:
            problems.append(f"{name}: link to missing file {href}")
        elif frag and frag not in ids.get(target, set()):
            problems.append(f"{name}: link to missing anchor {href}")


def _outside_blocks(el: ElementTree.Element, tag: str) -> list[ElementTree.Element]:
    """Elements ``tag`` that are not inside a typed block or a solution: the prose's own, which
    is what the Markdown outside typed blocks is counted against."""
    found: list[ElementTree.Element] = []
    for child in el:
        if {"block", "solution"} & set((child.get("class") or "").split()):
            continue
        if child.tag == tag:
            found.append(child)
        found += _outside_blocks(child, tag)
    return found


def epubcheck(epub: Path) -> list[str]:
    """What ``epubcheck`` says, when it is installed; nothing otherwise."""
    program = shutil.which("epubcheck")
    if not program:
        return []
    run = subprocess.run([program, "-q", str(epub)], capture_output=True, text=True)
    if not run.returncode:
        return []
    return [f"epubcheck: {line}" for line in (run.stdout + run.stderr).splitlines() if line.strip()]
