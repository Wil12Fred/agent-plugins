"""The table in ``apps/ARCHITECTURE.md``, enforced over source text.

Two rules per package: what it may import of ours, and what it must never name. "Name" covers
imports, environment variables, paths, row values and messages, so the second rule reads the
text and not only the syntax. Each rule has a control that shows it can fail.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

APPS = Path(__file__).resolve().parents[1]

OURS = {
    "opscore",
    "terminals",
    "claude_sessions",
    "codex_sessions",
    "gateway",
    "slackbridge",
    "slack_channel",
}

AGENT = r"claude|codex|anthropic|openai|ollama"
CHANNEL = r"slack"
TERMINAL = r"tmux|konsole|vscode|vs code"
GATEWAY = r"\bgateway\b"


@dataclass(frozen=True)
class Layer:
    """One row of the table."""

    package: str
    imports: frozenset[str]
    never: tuple[tuple[str, str], ...]
    """What it must not name, and the pattern that finds it."""
    exempt: frozenset[str] = frozenset()
    """Files that exist to hold old names; each must still need it."""
    pending: str = ""
    """Why this row's names do not hold yet; reported without failing the gate."""
    imports_too: bool = False
    """The imports do not hold yet either. Where they do, they are enforced already."""

    @property
    def module(self) -> str:
        return "slackbridge" if self.package == "slack-bridge" else self.package.replace("-", "_")


def layer(
    package: str,
    imports: str,
    never: dict[str, str],
    exempt: str = "",
    pending: str = "",
    imports_too: bool = False,
) -> Layer:
    return Layer(
        package,
        frozenset(imports.split()),
        tuple(never.items()),
        frozenset(exempt.split()),
        pending,
        imports_too,
    )


LAYERS = (
    layer("opscore", "", {}),
    layer(
        "terminals",
        "opscore",
        {"an agent": AGENT, "a channel": CHANNEL},
        pending="its VS Code host still reads an agent's directory; converted on its own branch",
    ),
    layer(
        "claude-sessions",
        "opscore terminals",
        {"another agent": "codex|openai", "a channel": CHANNEL, "the gateway": GATEWAY},
        pending="not converted to a product yet",
    ),
    layer(
        "codex-sessions",
        "opscore terminals",
        {"another agent": "claude|anthropic", "a channel": CHANNEL, "the gateway": GATEWAY},
        pending="not converted to a product yet",
    ),
    layer(
        "gateway",
        "opscore",
        {"an engine or worker": AGENT, "a channel": CHANNEL, "a terminal": TERMINAL},
        exempt="legacy.py",
    ),
    layer(
        "slack-bridge",
        "opscore gateway",
        {"an engine or worker": AGENT, "a terminal": TERMINAL},
        pending="not a channel plugin over the gateway yet",
        imports_too=True,
    ),
)


def imported(source: str) -> set[str]:
    """The top-level modules ``source`` imports, wherever in it."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def import_findings(row: Layer, source: str) -> list[str]:
    allowed = row.imports | {row.module}
    return sorted((imported(source) & OURS) - allowed)


def name_findings(row: Layer, source: str) -> list[str]:
    return [
        f"{number}: names {what}: {line.strip()[:80]}"
        for what, pattern in row.never
        for number, line in enumerate(source.splitlines(), 1)
        if re.search(pattern, line, re.IGNORECASE)
    ]


def files(row: Layer) -> list[Path]:
    found = sorted((APPS / row.package / "src").rglob("*.py"))
    assert found, f"{row.package}: no source found, so nothing was checked"
    return found


def rows(*, imports: bool) -> list[Any]:
    out = []
    for row in LAYERS:
        mark = pytest.mark.xfail(reason=row.pending, strict=False)
        pending = row.imports_too if imports else bool(row.pending)
        out.append(pytest.param(row, id=row.package, marks=[mark] if pending else []))
    return out


@pytest.mark.parametrize("row", rows(imports=True))
def test_a_package_imports_only_what_its_layer_may(row: Layer) -> None:
    found = {
        str(path.relative_to(APPS)): bad
        for path in files(row)
        if (bad := import_findings(row, path.read_text(encoding="utf-8")))
    }
    assert found == {}


@pytest.mark.parametrize("row", rows(imports=False))
def test_a_package_never_names_what_it_must_discover(row: Layer) -> None:
    found = {
        str(path.relative_to(APPS)): bad
        for path in files(row)
        if path.name not in row.exempt
        and (bad := name_findings(row, path.read_text(encoding="utf-8")))
    }
    assert found == {}


# --- controls -----------------------------------------------------------------
@pytest.mark.parametrize("row", LAYERS, ids=lambda r: r.package)
def test_the_import_rule_can_fail(row: Layer) -> None:
    """Control: every module of ours outside the row is caught, also inside a function, and
    every allowed one is not."""
    for module in OURS:
        for text in (f"import {module}.x", f"def f():\n    from {module} import x"):
            expected = [] if module in row.imports | {row.module} else [module]
            assert import_findings(row, text) == expected, module


NAMING: dict[str, dict[str, str]] = {
    "an agent": {"": "Claude"},
    "another agent": {"claude-sessions": "CODEX_HOME", "codex-sessions": "~/.claude"},
    "an engine or worker": {"": "codex"},
    "a channel": {"": "SLACK_TOKEN"},
    "a terminal": {"": "tmux attach"},
    "the gateway": {"": "the gateway's port"},
}


@pytest.mark.parametrize("row", LAYERS, ids=lambda r: r.package)
def test_the_naming_rule_can_fail(row: Layer) -> None:
    """Control: one sample per forbidden thing is caught in a string, and neutral text is not."""
    for what, _ in row.never:
        word = NAMING[what].get(row.package) or NAMING[what][""]
        assert [f for f in name_findings(row, f'X = "{word}"') if f"names {what}:" in f], what
    assert name_findings(row, 'X = "an engine answers in a thread"') == []


@pytest.mark.parametrize("row", [r for r in LAYERS if r.exempt], ids=lambda r: r.package)
def test_an_exemption_is_still_needed(row: Layer) -> None:
    """Rule: an exempt file that names nothing hides the next name somebody puts in it."""
    for name in row.exempt:
        [path] = [p for p in files(row) if p.name == name]
        assert name_findings(row, path.read_text(encoding="utf-8")), name


def test_every_package_of_the_stack_has_a_row() -> None:
    """Rule: a package nobody lists is a package nobody checks."""
    stack = {"opscore", "terminals", "claude-sessions", "codex-sessions", "gateway"}
    listed = {r.package for r in LAYERS}
    assert stack <= listed
    assert {p.name for p in APPS.iterdir() if p.name.startswith("slack")} <= listed
