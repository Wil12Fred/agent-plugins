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

import pytest

APPS = Path(__file__).resolve().parents[1]

OURS = {
    "opscore",
    "terminals",
    "claude_sessions",
    "codex_sessions",
    "agent_sessions",
    "slackbridge",
    "slack_app",
    "slack_channel",
    "totalpass",
    "transbank_sandbox",
    "mercadopago_sandbox",
    "mcphub",
    "jiractl",
    "slackctl",
    "gitlabctl",
    "review_monitor",
    "agentctl",
    "model_gateway",
    "anthropic_models",
    "ollama_models",
    "openai_models",
    "gateway_chat",
    "app_channel",
    "bookkit",
    "mathspeech",
    "device_watch",
    "chat_files",
    "sessions_api",
    "notifiers",
    "session_alerts",
}

AGENT = r"claude|codex|anthropic|openai|ollama"
# The authorization capability is a shared contract, not a concrete channel name.
# Keep ``slack_read_*`` available to the session manager while still refusing names
# of Slack or app-channel products.
CHANNEL = r"(?!slack_read_)(?<!read_)slack|app[-_]channel"
TERMINAL = r"tmux|konsole|vscode|vs code"
GATEWAY = r"\bagent[-_]sessions\b|(?<![-_])\bgateway\b(?![-_:])"
"""The session manager, by its name and by the one it had before. ``model-gateway`` and a
``gateway:<profile>`` backend are another product, which a launcher may name."""
SESSION_MANAGER = r"\bagent[-_]sessions\b"
"""The session manager by its name alone: for the model gateway, whose own name is the old one."""
ENGINE_KEYS = AGENT + r"|gateway[-_]chat"
"""Every engine by its key, the light one too: what a channel finds and never names."""
MODEL_GATEWAY = r"model[-_ ]gateway"
PROVIDERS = {
    "anthropic-models": r"openai|ollama|codex",
    "ollama-models": r"anthropic|claude|openai|codex",
    "openai-models": r"anthropic|claude|ollama|codex",
}
"""A provider package names its own service and no other."""
VENDORS = {
    "totalpass": "totalpass",
    "transbank-sandbox": "transbank",
    "mercadopago-sandbox": r"mercado.?pago",
}


@dataclass(frozen=True)
class Layer:
    """One row of the table."""

    package: str
    imports: frozenset[str]
    never: tuple[tuple[str, str], ...]
    """What it must not name, and the pattern that finds it."""
    exempt: tuple[tuple[str, str], ...] = ()
    """Files that may name it, and why. Each must still need it."""

    @property
    def exempt_files(self) -> set[str]:
        return {name for name, _ in self.exempt}

    @property
    def module(self) -> str:
        return {"slack-bridge": "slackbridge", "mcp-hub": "mcphub"}.get(
            self.package
        ) or self.package.replace("-", "_")


def layer(
    package: str,
    imports: str,
    never: dict[str, str],
    exempt: dict[str, str] | None = None,
) -> Layer:
    return Layer(
        package,
        frozenset(imports.split()),
        tuple(never.items()),
        tuple((exempt or {}).items()),
    )


LAYERS = (
    layer("opscore", "", {}),
    layer(
        "mcp-hub",
        "opscore",
        {
            "a product": r"jiractl|slackbridge|agentctl|\bjira\b",
            "an agent": AGENT,
            "a channel": CHANNEL,
            "the session manager": GATEWAY,
        },
    ),
    layer(
        "terminals",
        "opscore",
        {"an agent": AGENT, "a channel": CHANNEL},
        exempt={
            "legacy.py": "the published VS Code extension reads this inbox and matches this key"
        },
    ),
    layer(
        "claude-sessions",
        "opscore terminals",
        {"another agent": "codex|openai", "a channel": CHANNEL, "the session manager": GATEWAY},
        exempt={
            "legacy.py": "reads the variables and the file from when a channel's bridge owned them"
        },
    ),
    layer(
        "codex-sessions",
        "opscore terminals",
        {
            "another agent": "claude|anthropic",
            "a channel": CHANNEL,
            "the session manager": GATEWAY,
        },
    ),
    layer(
        "agent-sessions",
        "opscore",
        {"an engine or worker": AGENT, "a channel": CHANNEL, "a terminal": TERMINAL},
        exempt={
            "legacy.py": "reads the variables and the directory from when it was a channel's bridge"
        },
    ),
    layer(
        "slackctl",
        "opscore",
        {"an engine or worker": AGENT, "a terminal": TERMINAL, "the session manager": GATEWAY},
    ),
    layer(
        "gitlabctl",
        "opscore",
        {
            "an engine or worker": AGENT,
            "a channel": CHANNEL,
            "a terminal": TERMINAL,
            "the session manager": GATEWAY,
        },
    ),
    layer(
        "review-monitor",
        "opscore slackctl",
        {"an engine or worker": AGENT, "a terminal": TERMINAL, "the session manager": GATEWAY},
    ),
    layer(
        "slack-bridge",
        "opscore agent_sessions slackctl",
        {
            "an engine or worker": AGENT,
            "a terminal": TERMINAL,
            "its own app, which it must discover": r"slack_app\b",
        },
    ),
    layer(
        "slack-app",
        "opscore slackbridge",
        {"an engine or worker": AGENT, "a terminal": TERMINAL},
    ),
    layer(
        "app-channel",
        "opscore agent_sessions",
        {
            "an engine or worker": ENGINE_KEYS,
            "a terminal": TERMINAL,
            "another channel": r"slack",
            "the model gateway": MODEL_GATEWAY,
        },
    ),
    layer(
        "gateway-chat",
        "opscore",
        {
            "a provider or agent": AGENT,
            "a channel": CHANNEL,
            "the session manager": SESSION_MANAGER,
        },
    ),
    layer(
        "model-gateway",
        "opscore",
        {
            "a provider or agent": AGENT,
            "a channel": CHANNEL,
            "the session manager": SESSION_MANAGER,
        },
    ),
    layer(
        "bookkit",
        "opscore mathspeech",
        {"an agent": AGENT, "a channel": CHANNEL, "the session manager": GATEWAY},
    ),
    layer(
        "mathspeech",
        "",
        {"an agent": AGENT, "a channel": CHANNEL, "the session manager": GATEWAY},
    ),
    *(
        layer(
            package,
            "opscore model_gateway",
            {
                "another provider": pattern,
                "a channel": CHANNEL,
                "the session manager": SESSION_MANAGER,
            },
        )
        for package, pattern in PROVIDERS.items()
    ),
    layer(
        "chat-files",
        "",
        {"an agent": AGENT, "a channel": CHANNEL, "the session manager": SESSION_MANAGER},
    ),
    layer(
        "sessions-api",
        "chat_files mathspeech",
        {"another channel": r"slack"},
    ),
    layer(
        "notifiers",
        "opscore",
        {"an agent": AGENT, "a channel": CHANNEL, "the session manager": GATEWAY},
    ),
    layer(
        "session-alerts",
        "opscore notifiers",
        {"an agent": AGENT, "a channel": CHANNEL},
    ),
    layer("device-watch", "opscore notifiers", {"an agent": AGENT, "a channel": CHANNEL, "the session manager": GATEWAY}),  # noqa: E501
    *(
        layer(
            package,
            "opscore",
            {
                "another vendor": "|".join(v for p, v in VENDORS.items() if p != package),
                "an agent": AGENT,
                "a channel": CHANNEL,
                "the session manager": GATEWAY,
            },
        )
        for package in VENDORS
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


@pytest.mark.parametrize("row", LAYERS, ids=lambda r: r.package)
def test_a_package_imports_only_what_its_layer_may(row: Layer) -> None:
    found = {
        str(path.relative_to(APPS)): bad
        for path in files(row)
        if (bad := import_findings(row, path.read_text(encoding="utf-8")))
    }
    assert found == {}


@pytest.mark.parametrize("row", LAYERS, ids=lambda r: r.package)
def test_a_package_never_names_what_it_must_discover(row: Layer) -> None:
    found = {
        str(path.relative_to(APPS)): bad
        for path in files(row)
        if path.name not in row.exempt_files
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
    "the session manager": {"": "the agent-sessions port"},
    "another vendor": {"": "Mercado Pago", "mercadopago-sandbox": "Transbank"},
    "a product": {"": "jiractl"},
    "a provider or agent": {"": "Ollama"},
    "another channel": {"": "SLACK_TOKEN"},
    "its own app, which it must discover": {"": "slack_app"},
    "the model gateway": {"": "the model gateway's contract"},
    "another provider": {
        "anthropic-models": "OPENAI_API_KEY",
        "ollama-models": "anthropic-version",
        "openai-models": "ollama",
    },
}


@pytest.mark.parametrize("row", LAYERS, ids=lambda r: r.package)
def test_the_naming_rule_can_fail(row: Layer) -> None:
    """Control: one sample per forbidden thing is caught in a string, and neutral text is not."""
    for what, _ in row.never:
        word = NAMING[what].get(row.package) or NAMING[what][""]
        assert [
            f for f in name_findings(row, f'X = "{word}"') if f"names {what}:" in f
        ], what
    assert name_findings(row, 'X = "an engine answers in a thread"') == []


@pytest.mark.parametrize(
    "row", [r for r in LAYERS if r.exempt], ids=lambda r: r.package
)
def test_an_exemption_is_still_needed(row: Layer) -> None:
    """Rule: an exempt file that names nothing hides the next name somebody puts in it."""
    for name, reason in row.exempt:
        assert len(reason) > 20, f"{name}: an exemption says why"
        [path] = [p for p in files(row) if p.name == name]
        assert name_findings(row, path.read_text(encoding="utf-8")), name


def test_every_package_of_the_stack_has_a_row() -> None:
    """Rule: a package nobody lists is a package nobody checks."""
    stack = {
        "opscore",
        "terminals",
        "claude-sessions",
        "codex-sessions",
        "agent-sessions",
        "mcp-hub",
        "model-gateway",
        "gateway-chat",
        "app-channel",
        *PROVIDERS,
        *VENDORS,
    }
    listed = {r.package for r in LAYERS}
    assert stack <= listed
    assert {p.name for p in APPS.iterdir() if p.name.startswith("slack")} <= listed


def test_the_model_gateway_is_not_the_session_manager() -> None:
    """Control: a launcher may name ``model-gateway`` and a ``gateway:<profile>`` backend;
    the session manager's old name, alone, is still caught."""
    [row] = [r for r in LAYERS if r.package == "claude-sessions"]
    for text in ('X = "model-gateway"', 'X = "gateway:local"', "gateway_url = 1"):
        assert name_findings(row, text) == [], text
    assert name_findings(row, 'X = "the gateway port"')


def test_a_channel_names_no_engine_and_no_engine_names_it() -> None:
    """Control: the application channel may not name the light engine it is usually served
    by, and the engines may not name it; neutral words about keys and schemas pass."""
    [channel] = [r for r in LAYERS if r.package == "app-channel"]
    [claude] = [r for r in LAYERS if r.package == "claude-sessions"]
    assert name_findings(channel, 'engine = "gateway-chat"')
    assert name_findings(claude, "see app_channel.server")
    for row in (channel, claude):
        assert name_findings(row, 'X = "a keyed session answers with an object"') == []


def test_no_row_is_waiting() -> None:
    """Rule: a layer that does not hold is a red gate, not a note nobody reads."""
    source = Path(__file__).read_text(encoding="utf-8")
    assert "mark." + "xfail" not in source and "mark." + "skip" not in source


def test_the_previous_entry_point_group_is_gone() -> None:
    """Rule: plugins register under the session manager's groups alone. Nothing reads the
    bridge's own group, nor the ``gateway.*`` groups from before the package was renamed."""
    for project in sorted(APPS.glob("*/pyproject.toml")):
        text = project.read_text(encoding="utf-8")
        assert "slackbridge.engines" not in text, project
        assert '"gateway.' not in text, project
