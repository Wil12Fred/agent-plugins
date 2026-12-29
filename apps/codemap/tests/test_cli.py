"""The command: its envelope, its refusals, and the figure check it pipes to."""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import EXPRESS, envelope

from codemap.figures import CHECK_VARIABLE


@pytest.fixture
def model(tmp_path: Path, run: Any) -> Path:
    path = tmp_path / "model.json"
    code, out, _ = run("--json", "scan", str(EXPRESS), "-o", str(path))
    assert code == 0, out
    return path


@pytest.fixture(autouse=True)
def _no_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CHECK_VARIABLE, raising=False)


def test_json_is_a_root_option_and_every_answer_is_one_envelope(run: Any, model: Path) -> None:
    """Rule: ``--json`` goes before the subcommand and the answer is one JSON envelope.
    Control: after the subcommand it is a usage error, still one envelope with exit 2."""
    code, out, _ = run("--json", "cases", str(model), "GET /api/orders/:id")
    assert code == 0 and envelope(out)["data"]["route"] == "GET /api/orders/:id"
    code, out, _ = run("--json", "cases", str(model), "GET /api/orders/:id", "--json")
    assert code == 2 and envelope(out)["ok"] is False


def test_scan_writes_the_model_and_refuses_what_is_not_an_app(run: Any, tmp_path: Path) -> None:
    """Rule: scan refuses a missing directory and one with no JS/TS source, rather than writing
    an empty model that reads as "this app uses nothing". Control: the fixture is scanned."""
    code, out, _ = run("--json", "scan", str(tmp_path / "missing"))
    assert code != 0 and "not a directory" in envelope(out)["message"]
    (tmp_path / "empty").mkdir()
    (tmp_path / "empty" / "README.md").write_text("no code\n")
    code, out, _ = run("--json", "scan", str(tmp_path / "empty"))
    assert code != 0 and "no .js/.ts source" in envelope(out)["message"]
    code, out, _ = run("scan", str(EXPRESS))
    data = json.loads(out)
    assert code == 0 and data["codemap"] == 1 and data["edges"]


def test_a_file_that_is_not_a_model_is_refused(run: Any, tmp_path: Path) -> None:
    """Rule: mermaid, figures and cases read only a codemap model. Control: a model is read."""
    other = tmp_path / "other.json"
    other.write_text('{"nodes": []}')
    code, out, _ = run("--json", "mermaid", str(other))
    assert code != 0 and "not a codemap model" in envelope(out)["message"]


def test_mermaid_writes_markdown_with_its_diagrams(run: Any, model: Path) -> None:
    """Rule: the page holds the flowchart and one sequence per flow; --json gives each apart."""
    code, out, _ = run("mermaid", str(model))
    assert code == 0 and out.count("```mermaid") == 8
    code, out, _ = run("--json", "mermaid", str(model))
    data = envelope(out)["data"]
    assert data["map"].startswith("flowchart LR") and len(data["flows"]) == 7


def test_figures_refuse_when_no_check_is_configured_naming_the_variable(
    run: Any, model: Path
) -> None:
    """Rule: with no check configured, figures refuse with a ConfigError that names
    CODEMAP_FIGURE_CHECK, and write nothing. An empty value is refused the same way."""
    code, out, _ = run("--json", "figures", str(model))
    said = envelope(out)
    assert code == 2 and said["error"] == "ConfigError" and CHECK_VARIABLE in said["message"]
    code, out, _ = run("--json", "figures", str(model), "--figure-check", " ")
    assert code == 2 and "is empty" in envelope(out)["message"]


def test_no_validate_writes_the_figures_and_says_they_were_not_checked(
    run: Any, model: Path, tmp_path: Path
) -> None:
    """Rule: --no-validate skips the check and says so, in the envelope and on stderr."""
    code, out, _ = run("--json", "figures", str(model), "--no-validate")
    data = envelope(out)["data"]
    assert code == 0 and data["validated"] is False and "not validated" in data["note"]
    target = tmp_path / "figs.json"
    code, out, err = run("figures", str(model), "--no-validate", "-o", str(target))
    assert code == 0 and "not validated" in out and "not validated" in err
    assert len(json.loads(target.read_text())) == 8


def test_the_check_reads_the_figures_on_stdin_and_its_exit_decides(
    run: Any, model: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the configured command gets the JSON array on stdin through the shell; exit 0
    is valid. Control: a non-zero exit is an error carrying the command's stderr."""
    seen = tmp_path / "seen.json"
    monkeypatch.setenv(CHECK_VARIABLE, f"cat > {shlex.quote(str(seen))}")
    code, out, _ = run("--json", "figures", str(model))
    assert code == 0 and envelope(out)["data"]["validated"] is True
    assert [f["kind"] for f in json.loads(seen.read_text())][0] == "graph"
    script = "import sys; sys.stderr.write('figure 3: bad'); sys.exit(1)"
    refuse = f"{shlex.quote(sys.executable)} -c {shlex.quote(script)}"
    monkeypatch.setenv(CHECK_VARIABLE, refuse)
    code, out, _ = run("--json", "figures", str(model))
    said = envelope(out)
    assert code != 0 and said["error"] == "ValidationError"
    assert "exit 1" in said["message"] and said["detail"] == "figure 3: bad"


def test_the_option_wins_over_the_variable(
    run: Any, model: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: --figure-check is used in place of the variable. Control: the variable alone
    would have failed."""
    monkeypatch.setenv(CHECK_VARIABLE, "exit 3")
    code, _, _ = run("--json", "figures", str(model))
    assert code != 0
    code, out, _ = run("--json", "figures", str(model), "--figure-check", "cat >/dev/null")
    assert code == 0 and envelope(out)["data"]["note"] == "validated by --figure-check"


def test_cases_write_markdown_and_json(run: Any, model: Path) -> None:
    """Rule: cases is a Markdown table, or JSON under --json; an unknown flow is not found."""
    code, out, _ = run("cases", str(model), "post-api-orders")
    assert code == 0 and out.startswith("## POST /api/orders") and "| 1 | positive |" in out
    code, out, _ = run("--json", "cases", str(model), "nowhere")
    assert code == 4 and envelope(out)["error"] == "NotFoundError"


def test_codemap_sends_nothing_anywhere() -> None:
    """Rule: codemap is offline: no module of it imports a network client. Control: the
    pattern finds the import it looks for when one is there."""
    pattern = re.compile(
        r"^\s*(?:import|from)\s+(socket|urllib|http|requests|httpx|aiohttp)\b", re.M
    )
    assert pattern.search("import socket\n")
    src = Path(__file__).parents[1] / "src" / "codemap"
    for path in src.glob("*.py"):
        assert not pattern.search(path.read_text()), path
