"""JSON Schema draft-07 for the contract: :mod:`opscore.jsonschema`, under its old name here.

The validator moved to ``opscore`` when a second product needed it (a channel validates every
answer it relays); one copy, so the two never disagree about what an answer may be.
"""

from __future__ import annotations

from opscore.jsonschema import KEYWORDS, TYPES, check, parse_answer, partial, validate

__all__ = ["KEYWORDS", "TYPES", "check", "parse_answer", "partial", "validate"]
