"""bookkit's failures, on the shared taxonomy: each carries its exit code."""

from __future__ import annotations

from collections.abc import Sequence

from opscore.errors import GuardError, NotFoundError, ValidationError

from bookkit.book import Problem


class BookProblems(ValidationError):
    """A book breaks the format's rules; every problem is kept, not only the first."""

    def __init__(self, book: str, problems: Sequence[Problem]) -> None:
        shown = "\n".join(p.render() for p in problems[:20])
        more = f"\n... and {len(problems) - 20} more" if len(problems) > 20 else ""
        super().__init__(f"{book}: {len(problems)} problem(s)", detail=shown + more)
        self.problems = list(problems)
        self.book = book

    def as_dict(self) -> dict[str, object]:
        payload = super().as_dict()
        payload["problems"] = [p.as_dict() for p in self.problems]
        return payload


class OutsideRoot(GuardError):
    """A write would land outside the books root it was confined to."""


class DuplicateBook(ValidationError):
    """Two books of a library share an id."""


class UnknownAudience(NotFoundError):
    """An audience the book does not declare."""


class Restricted(GuardError):
    """What was asked for is not for the audience asking: it names who may know it, never
    what it says."""
