"""What a push says. Never what is asked: it shows on a locked screen, and it may be a command."""

from __future__ import annotations

import re
import unicodedata

WORDS = {
    "en": {
        "permission": "needs your approval",
        "answer": "asks you something",
        "other": "waits for you",
        "many": "{count} sessions wait for you",
    },
    "es": {
        "permission": "necesita tu aprobación",
        "answer": "te pregunta algo",
        "other": "te espera",
        "many": "{count} sesiones te esperan",
    },
}


def need(kind: str, language: str) -> str:
    words = WORDS[language]
    return words.get(kind if kind in ("permission", "answer") else "other", "")


def one(name: str, kind: str, language: str) -> str:
    return f"✋ {name} {need(kind, language)}"


def many(names: list[str], language: str) -> str:
    return f"✋ {WORDS[language]['many'].format(count=len(names))}: {', '.join(names)}"


def slug(text: str) -> str:
    """``text`` for a web address, still readable: it is what the person sees."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:60] or "session"
