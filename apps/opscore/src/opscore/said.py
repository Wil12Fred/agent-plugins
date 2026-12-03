"""A sentence with a code, so whoever shows it can say it in another language.

Packages speak English. A caller that speaks to people in something else renders ``code`` and
``params`` with its own template instead of matching on the English, which would break with the
first reworded message. It is a ``str``: who does not care reads the sentence as it is.
"""

from __future__ import annotations

from typing import Any


class Said(str):
    """``Said(text, code, **params)``: the sentence, and what it is made of.

    A param may itself be a :class:`Said` (why it failed, inside what failed).
    """

    code: str
    params: dict[str, Any]

    def __new__(cls, text: str, code: str = "", **params: Any) -> Said:
        made = super().__new__(cls, text)
        made.code, made.params = code, params
        return made


def said(template: str, code: str, **params: Any) -> Said:
    """The English ``template`` filled with ``params``, under ``code``."""
    return Said(template.format(**params), code, **params)
