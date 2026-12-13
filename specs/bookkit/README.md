# bookkit: books as structured sources - check, ebook, bundle, MCP

Status: **implemented** (2026-12-09): `apps/bookkit`. Neutral: names no
application. Measured against the owner's knowledge base (read-only, on a snapshot):
`bookkit check` gives the previous checker's results on every book (the books written
before v1 all pass; books still being written fail on the same unwritten chapters as before);
`bookkit epub` gives the same EPUB as `build_epub.py` byte for byte apart from the build
date for every book without typed blocks, and the same chapters, anchors, nav and check
results for those with them; the bundle's outline equals the consuming importer's on every
book. Two departures, in the package README: the code-span rule is per line in typed blocks
and per paragraph in chapter prose (the existing books wrap spans inside a paragraph), and a
translation may lack a typed block but not invent one.

## Why

A teaching book written in Markdown is read by people (as an EPUB) and by
programs (an app that builds a course from it). Today the owner's knowledge
base carries its own scripts (`check_book.py`, `build_epub.py`,
`contents.py`) and the consuming app copies the outline and text with its own
(`reference_outline.py`, `reference_text.py`). Exercises and solutions are not
in the books at all. bookkit makes one documented format and one toolkit for
it, so a book is the single source of theory, exercises and solutions.

## The format (book format v1)

A book is a directory:

```
<book>/
  book.toml            id, title, language, version, levels (e.g. beginner/intermediate/advanced)
  NN-<slug>.md         chapters; every heading carries <a id="N.M..."></a> and its number
  concept-map.json     concepts: id, title, level, the sections that teach them
  hints/<lang>.json    per-section hints in other languages
  translations/<lang>/ optional full translation, one file per chapter (same anchors)
```

Inside chapters, fenced blocks with a type carry structure (YAML bodies):

| block | fields |
|---|---|
| `definition` | `id`, `term`, `text` |
| `theorem` | `id`, `name?`, `statement`, `proof?` |
| `example` | `id`, `problem`, `solution` |
| `exercise` | `id`, `type` (`choice` / `multi-choice` / `short-answer` / `fill-blank`), `level`, `concept`, `prompt`, `options?`, `answer` (option id(s) or accepted strings), `hint`, `solution`, `figure?` (a figure spec, the consuming app renders it) |
| `mistake` | `id`, `concept`, `wrong`, `right`, `why` |

Rules: ids unique in the book; `concept` in the concept map; `level` in
`book.toml`; a choice answer among the options; every exercise has a solution;
an inline code span never runs over a line break.

### v1 addition: translations declared in book.toml (2026-12-09)

A full translation travels with its book, so that an application importing the
bundle gets the translated sections too:

```
<book>/
  book.toml                    [translations]
                               es = "translations/es"
  translations/es/NN-<slug>.md the book's chapter files, translated
```

- `[translations]` maps a language code (not the book's own language) to a
  folder inside the book; `translations/<lang>` is the convention. A book
  without the table keeps the v1 reading (every folder under `translations/` is
  a translation), so every v1 book stays valid; once the table is there, a
  folder under `translations/` it does not name is a problem.
- A translation has every chapter, with the book's file names. What it
  translates is prose: heading titles, paragraphs, table cells, and the text
  fields of typed blocks (`term`, `text`, `name`, `statement`, `proof`,
  `problem`, `solution`, `prompt`, option `text`, `hint`, `wrong`, `right`,
  `why`, a figure's `caption`/`alt`/`title`/labels).
- What it keeps, section by section, and `bookkit check` verifies: the same
  headings (anchor, number, level, order); every code span (it may add its
  own), URL and link target; code blocks byte for byte; tables with as many
  rows; typed blocks with the same id, kind and section and the same fields,
  `type`, `level`, `concept`, `answer` and option ids unchanged, the figure's
  data unchanged, every code span of each text field kept. It may still lack a
  typed block, never invent one.
- `bookkit export` already carried translations in bundle v1:
  `translations.<lang>` holds the translation's `chapters`, its `outline`
  (`locator`, `title`, `text`: each section's own text, byte for byte, so a
  chapter file is its preamble plus its sections' text) and its `blocks`. The
  schema does not change; a consumer joins a translated section to the book's
  by `locator`.

## Commands (package `bookkit`, CLI `bookkit`)

- `bookkit check <book>` - anchors, numbering, links, blocks, the rules above,
  hints and translations (same anchors, code spans kept). Exit non-zero with
  every problem listed.
- `bookkit contents <book> --write` - the generated `00-contents.md`.
- `bookkit epub <book>` - EPUB 3 (solutions collected at each chapter's end)
  and an HTML folder; replaces the knowledge base's `build_epub.py`.
- `bookkit export <book> --json OUT` - the **book bundle**: book metadata,
  outline (locator, depth, title), each section's own text, concept map, every
  typed block with its section locator, hints and translations; versioned JSON
  Schema `bundle-v1.schema.json` shipped with the package.
- `bookkit new-book`, `bookkit add-section`, `bookkit add-exercise`,
  `bookkit add-concept` - scaffold and append with correct numbering/anchors.
- `bookkit mcp` - an MCP server exposing the same as tools: `book_outline`,
  `book_section_get`, `book_section_add`, `book_exercise_add`,
  `book_concept_add`, `book_check`, `book_export`. Writes only inside the
  configured books root.

## Adoption by a knowledge base

The knowledge base keeps only content: its `.mcp.json` points at
`bookkit mcp --root books/`, its Makefile wraps `bookkit check|epub|export`,
and its own scripts are removed once `bookkit check` passes on every existing
book (existing books have no typed blocks yet; that is valid).

## Acceptance

1. `bookkit check` passes on every existing book of the owner's knowledge base
   unchanged, and fails with named problems on a fixture with a bad exercise.
2. `bookkit epub` output matches what `build_epub.py` produced for the same
   book (same chapters, anchors, checks).
3. `bookkit export` on a fixture book validates against `bundle-v1.schema.json`;
   the bundle is deterministic (byte-identical across runs).
4. The MCP tools round-trip: `book_exercise_add` then `book_check` passes.
5. `make check`, `make namegate` green.

## Future work

- Let a `mistake` block carry extra wrong/right pairs (for example an optional
  `more: [{wrong, right}]`). Bundle v1 gives a mistake exactly one pair, so a consumer that
  wants two examples of each mistake cannot get them from the book.
