"""bookkit's one setting: the books root the MCP server is confined to.

Read, highest first, from ``--root``, ``BOOKKIT_ROOT``, then ``root`` in
``$XDG_CONFIG_HOME/bookkit/config.toml`` (or the file ``BOOKKIT_CONFIG`` names). There is no
default: a server that guessed a directory would write books where nobody looks for them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from opscore import config

PRODUCT = config.Product(
    "bookkit",
    (
        config.Setting(
            "root",
            config.path,
            None,
            "the directory of books the MCP server reads and writes; nothing outside it",
            env="BOOKKIT_ROOT",
        ),
    ),
)


def load(root: Path | None = None) -> config.Config:
    options: dict[str, Any] = {"root": root.expanduser().resolve() if root else None}
    return PRODUCT.load(options=options)


def books_root(root: Path | None = None) -> Path:
    """The books root, or a refusal naming ``BOOKKIT_ROOT``."""
    found: Path = load(root).need("root")
    return found
