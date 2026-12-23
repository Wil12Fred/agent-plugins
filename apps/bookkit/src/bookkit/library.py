"""A library: the books under one directory, named the way every tool names a book.

Two shapes, one interface:

* **a books root** (``bookkit mcp --root``): each directory right under the root that has
  chapter files is a book, named by its directory (as before);
* **a library** (``bookkit mcp --library``): every folder anywhere under the directory that
  has a ``book.toml`` or chapter files is a book (a book's own folders are not searched for
  more), named by its ``book.toml`` ``id``. Two books with one id are refused: a fact lives in
  one book, never in two.

A tool that works on several books takes the one argument :data:`BOOKS_SCHEMA` describes,
``books``, an optional list of book names (missing: every book), read by :meth:`select`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import NotFoundError, ValidationError

from bookkit.book import BOOK_ID, META_FILE, chapter_files, read_meta
from bookkit.errors import DuplicateBook, OutsideRoot

BOOKS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {"type": "string"},
    "description": (
        "The books to work on, by the name every tool takes (a library's book ids, a root's "
        "directory names). Missing: every book."
    ),
}
"""The book-or-library argument, ``books``: one shape for every tool that takes it."""


def is_book(folder: Path) -> bool:
    """Whether ``folder`` holds a book: a ``book.toml`` or chapter files."""
    return (folder / META_FILE).is_file() or bool(chapter_files(folder))


@dataclass(frozen=True)
class Library:
    """The books under ``root``: a books root's directories, or (``nested``) a library's
    books anywhere under it, by id."""

    root: Path
    nested: bool = False

    def books(self) -> dict[str, Path]:
        """Every book's name and folder, in name order."""
        if not self.nested:
            return {
                p.name: p for p in sorted(self.root.iterdir()) if p.is_dir() and chapter_files(p)
            }
        top = self.root.resolve()
        found: dict[str, Path] = {}
        for folder, dirs, _ in os.walk(self.root):
            here = Path(folder)
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            if not is_book(here):
                continue
            dirs[:] = []  # a book's own folders (translations, hints) hold no more books
            if not here.resolve().is_relative_to(top):
                continue  # a link out of the library
            ident = read_meta(here, []).id
            if ident in found:
                first, second = (p.relative_to(self.root) for p in (found[ident], here))
                raise DuplicateBook(
                    f"two books under {self.root} have the id {ident}: {first} and {second}",
                    detail="a book's id is its name in the library: give each its own",
                )
            found[ident] = here
        return dict(sorted(found.items()))

    def path(self, name: str) -> Path:
        """The folder of the book ``name``; refuses a name that is not a plain book id."""
        if not BOOK_ID.match(name):
            raise ValidationError(
                f"book {name!r} is not a book id", detail="lowercase letters, digits and -"
            )
        if not self.nested:
            found = self.root / name
            if not found.resolve().is_relative_to(self.root.resolve()):
                raise OutsideRoot(f"book {name} resolves outside {self.root}")
            if not found.is_dir():
                raise NotFoundError(f"no book {name} under {self.root}")
            return found
        books = self.books()
        if name not in books:
            raise NotFoundError(f"no book {name} under {self.root}")
        return books[name]

    def select(self, arguments: dict[str, Any]) -> tuple[list[tuple[str, Path]], bool]:
        """The books a call's ``books`` argument names (each refused as :meth:`path` refuses
        it), or every book; and whether the call named them."""
        named = arguments.get("books")
        if named is None:
            return list(self.books().items()), False
        if not isinstance(named, list) or not all(isinstance(n, str) for n in named):
            raise ValidationError("`books` is a list of book names")
        return [(n, self.path(n)) for n in dict.fromkeys(named)], True
