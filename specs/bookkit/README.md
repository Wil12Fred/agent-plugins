# bookkit: books as structured sources - check, ebook, bundle, MCP

Status: **implemented** (2026-12-08), not yet committed: `apps/bookkit`. Neutral: names no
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
