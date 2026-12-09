"""The agent registry: a declared map of sessions, checked against what is live.

What is being defended, in order of how much it costs when it breaks:

* a hand-off by name must reach exactly one session — so a duplicate name and a
  hand-off to a name nobody declared are errors, not warnings;
* "could not tell" must never read as "is down" — an absent `claude` binary or
  an unfamiliar JSON shape is *unknown*, and unknown does not fail the gate;
* the SessionStart hook must never cost a session its start, and must cost a
  project with no registry nothing at all.

The live fixture is a real `claude agents --json` capture with every name, path
and id replaced; only the shape and the enum-like fields (`kind`, `state`,
`status`) are original.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentctl import registry
from agentctl.cli import app
from agentctl.errors import NotFoundError, ValidationError

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
FIXTURE = HERE / "fixtures" / "claude-agents.json"
EXAMPLE = PLUGIN / "examples" / "agents.toml"
HOOK = PLUGIN / "hooks" / "session_start.py"

VALID = """
version = 1
project = "example"

[[session]]
name = "alpha"
role = "first"
cwd = "."
policy = "ensure"
start = "claude --name alpha"
handoff_to = ["beta"]

[[session]]
name = "beta"
role = "second"
cwd = "sub"
policy = "manual"
start = "claude --name beta"
"""


def parse(text: str) -> dict[str, object]:
    import tomllib

    return tomllib.loads(text)


def errors_for(text: str) -> list[str]:
    return registry.validate_data(parse(text))


def write(tmp_path: Path, text: str, rel: str = ".claude/agents.toml") -> Path:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --- schema ------------------------------------------------------------------


def test_a_valid_registry_has_no_errors() -> None:
    """Rule (control): a well-formed file validates clean.

    Without it, every refusal below would also pass against a validator that
    rejects everything.
    """
    assert errors_for(VALID) == []
    assert registry.validate_data(parse(EXAMPLE.read_text(encoding="utf-8"))) == []


def test_an_unknown_top_level_key_is_an_error_naming_it() -> None:
    """Rule: unknown keys are refused — a typo silently ignored is a rule nobody enforces."""
    errors = errors_for('owner = "x"\n' + VALID)
    assert any(e.startswith("owner:") and "unknown" in e for e in errors)


def test_an_unknown_session_key_is_an_error_naming_it() -> None:
    """Rule: `handof_to` (a typo) must not quietly become "no hand-offs"."""
    errors = errors_for(VALID.replace('handoff_to = ["beta"]', 'handof_to = ["beta"]'))
    assert any("session[0] (alpha).handof_to: unknown key" in e for e in errors)


def test_a_duplicate_session_name_is_an_error() -> None:
    """Rule: a name two sessions hold delivers a message to one of them."""
    errors = errors_for(VALID.replace('name = "beta"', 'name = "alpha"'))
    assert any("session[1] (alpha).name: duplicate of session[0]" in e for e in errors)


def test_a_dangling_handoff_is_an_error() -> None:
    """Rule: a hand-off to an undeclared name is a lost message written down in advance."""
    errors = errors_for(VALID.replace('handoff_to = ["beta"]', 'handoff_to = ["gamma"]'))
    assert any("handoff_to: 'gamma' is not a declared session" in e for e in errors)


def test_a_handoff_to_itself_is_an_error() -> None:
    """Rule: a session handing off to itself is a loop, not a hand-off."""
    errors = errors_for(VALID.replace('handoff_to = ["beta"]', 'handoff_to = ["alpha"]'))
    assert any("handoff_to: 'alpha' is this session itself" in e for e in errors)


@pytest.mark.parametrize("key", ["name", "role", "cwd", "policy", "start"])
def test_a_missing_required_session_key_is_an_error_naming_it(key: str) -> None:
    """Rule: every session says who it is, what it does, where, how it is kept and started."""
    # The first occurrence of each of these keys is the first session's.
    text = re.sub(rf"^{key} = .*$\n", "", VALID, count=1, flags=re.MULTILINE)
    assert text.count(f"\n{key} =") == 1, "the edit must remove exactly one session's key"
    errors = errors_for(text)
    assert any(f".{key}: required key is missing" in e for e in errors)


@pytest.mark.parametrize("key", ["version", "project"])
def test_a_missing_top_level_key_is_an_error_naming_it(key: str) -> None:
    """Rule: `version` and `project` are required."""
    text = "\n".join(line for line in VALID.splitlines() if not line.startswith(f"{key} ="))
    assert any(e == f"{key}: required top-level key is missing" for e in errors_for(text))


def test_a_registry_without_sessions_is_an_error() -> None:
    """Rule: a map with nobody on it is a mistake, not an empty answer."""
    assert "session: required top-level key is missing" in errors_for(
        'version = 1\nproject = "x"\n'
    )


def test_an_unknown_policy_is_an_error() -> None:
    """Rule: policy is ensure, verify or manual — `always` would be read as manual by nobody."""
    errors = errors_for(VALID.replace('policy = "ensure"', 'policy = "always"'))
    assert any("session[0] (alpha).policy: must be one of" in e for e in errors)


def test_an_unsupported_version_is_an_error() -> None:
    """Rule: a future schema must be refused, not half-read."""
    assert any(
        e.startswith("version:") for e in errors_for(VALID.replace("version = 1", "version = 2"))
    )


def test_a_list_field_must_be_a_list_of_strings() -> None:
    """Rule: `owns = "x"` would otherwise be iterated as characters."""
    errors = errors_for(VALID.replace('handoff_to = ["beta"]', 'owns = "everything"'))
    assert any("session[0] (alpha).owns: must be a list" in e for e in errors)


def test_a_name_must_be_addressable() -> None:
    """Rule: the name is a SendMessage address, so whitespace in it is refused."""
    errors = errors_for(
        VALID.replace('name = "beta"', 'name = "the beta"').replace('["beta"]', '["the beta"]')
    )
    assert any(".name: 'the beta' must be letters" in e for e in errors)


def test_every_error_is_reported_at_once() -> None:
    """Rule: one run lists every problem, so fixing a file is not one error per run."""
    text = "extra = 1\n" + VALID.replace('policy = "ensure"', 'policy = "x"').replace(
        '["beta"]', '["nobody"]'
    )
    assert len(errors_for(text)) >= 3


def test_load_refuses_invalid_toml_and_a_missing_file(tmp_path: Path) -> None:
    """Rule: a broken file is a ValidationError, a missing one NotFoundError naming the env var."""
    with pytest.raises(ValidationError):
        registry.load(write(tmp_path, "version = = 1"))
    with pytest.raises(NotFoundError) as caught:
        registry.load(tmp_path / "absent.toml")
    assert registry.ENV_FILE in str(caught.value)
    with pytest.raises(ValidationError) as invalid:
        registry.load(write(tmp_path, VALID.replace('["beta"]', '["gamma"]')))
    assert "gamma" in str(invalid.value)


def test_relative_cwd_resolves_against_the_project_not_dot_claude(tmp_path: Path) -> None:
    """Rule: in `<project>/.claude/agents.toml`, `cwd = "."` means the project."""
    loaded = registry.load(write(tmp_path, VALID))
    assert loaded.get("alpha").cwd == tmp_path.resolve()  # type: ignore[union-attr]
    assert loaded.get("beta").cwd == (tmp_path / "sub").resolve()  # type: ignore[union-attr]
    elsewhere = registry.load(write(tmp_path, VALID, rel="maps/agents.toml"))
    assert elsewhere.get("alpha").cwd == (tmp_path / "maps").resolve()  # type: ignore[union-attr]


def test_agents_folder_registry_resolves_against_the_project(tmp_path: Path) -> None:
    """Rule: `<project>/agents/registry.toml` is a conventional home too; `cwd = "."` is the
    project, not `agents/`. Control: an `agents.toml` in any other folder still resolves
    against that folder."""
    loaded = registry.load(write(tmp_path, VALID, rel="agents/registry.toml"))
    assert loaded.get("alpha").cwd == tmp_path.resolve()  # type: ignore[union-attr]
    other = registry.load(write(tmp_path, VALID, rel="other/registry.toml"))
    assert other.get("alpha").cwd == (tmp_path / "other").resolve()  # type: ignore[union-attr]


def test_find_registry_prefers_the_agents_folder_and_the_nearest_directory(
    tmp_path: Path,
) -> None:
    """Rule: in one directory `agents/registry.toml` wins over `.claude/agents.toml`; a nearer
    directory wins over a farther one whatever its file is called. Failure it prevents: a
    project that moved its registry out of `.claude/` kept being served the stale copy."""
    root = tmp_path.resolve()
    write(root, VALID, rel=".claude/agents.toml")
    assert registry.find_registry(root, {}) == root / ".claude" / "agents.toml"
    write(root, VALID, rel="agents/registry.toml")
    assert registry.find_registry(root, {}) == root / "agents" / "registry.toml"
    inner = root / "svc"
    write(inner, VALID, rel=".claude/agents.toml")
    (inner / "deep").mkdir()
    assert registry.find_registry(inner / "deep", {}) == inner / ".claude" / "agents.toml"


# --- subagent definitions -----------------------------------------------------


def test_frontmatter_reads_plain_quoted_and_folded_values() -> None:
    """Rule: descriptions are usually `>` folded blocks; reading only one-liners drops them."""
    text = (
        '---\nname: "checker"\ndescription: >\n  Checks things.\n  Twice.\ntools: Read\n---\nbody\n'
    )
    assert registry.frontmatter(text) == {
        "name": "checker",
        "description": "Checks things. Twice.",
        "tools": "Read",
    }
    assert registry.frontmatter("no frontmatter here") == {}


def _make_project(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """The example registry inside a fictitious project with agents on disk."""
    project = tmp_path / "shop"
    (project / "services" / "api" / ".claude" / "agents").mkdir(parents=True)
    (project / "docs").mkdir()
    (project / ".claude" / "agents").mkdir(parents=True)
    (project / ".claude" / "agents.toml").write_text(EXAMPLE.read_text(encoding="utf-8"))
    (project / ".claude" / "agents" / "repo-auditor.md").write_text(
        "---\nname: repo-auditor\ndescription: >\n  Audits the repository.\n---\n"
    )
    (project / "services" / "api" / ".claude" / "agents" / "test-runner.md").write_text(
        "---\nname: test-runner\ndescription: Runs the suite.\n---\n"
    )
    config = tmp_path / "config"
    plugin_install = tmp_path / "plugin-install"
    (plugin_install / "agents").mkdir(parents=True)
    (plugin_install / "agents" / "research-analyst.md").write_text(
        "---\nname: research-analyst\ndescription: Reads other people's tools.\n---\n"
    )
    (config / "plugins").mkdir(parents=True)
    (config / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {"version": 2, "plugins": {"agent-toolkit@m": [{"installPath": str(plugin_install)}]}}
        )
    )
    return project, {"CLAUDE_CONFIG_DIR": str(config)}


# --- render -------------------------------------------------------------------


def test_render_has_a_section_per_session_the_graph_and_subagent_descriptions(
    tmp_path: Path,
) -> None:
    """Rule: the human map shows every session, every hand-off edge, and what each subagent does."""
    project, env = _make_project(tmp_path)
    loaded = registry.load(project / ".claude" / "agents.toml")
    out = registry.render(loaded, lambda s: registry.agent_definitions(s.cwd, env))

    for name in ("coordinator", "api-worker", "docs-writer"):
        assert f"## `{name}`" in out
    assert "| `coordinator` | `api-worker` |" in out
    assert "| `coordinator` | `docs-writer` |" in out
    assert "| `api-worker` | `coordinator` |" in out
    assert "| `docs-writer` | `coordinator` |" in out
    assert "| `coordinator` | `repo-auditor` | project | Audits the repository. |" in out
    assert "| `coordinator` | `agent-toolkit:research-analyst` | plugin:agent-toolkit |" in out
    assert "| `api-worker` | `test-runner` | project | Runs the suite. |" in out


def test_render_lists_a_subagent_with_no_definition_instead_of_dropping_it(
    tmp_path: Path,
) -> None:
    """Rule: a declared subagent nobody defined is a finding; silence would hide it."""
    project, env = _make_project(tmp_path)
    (project / "services" / "api" / ".claude" / "agents" / "test-runner.md").unlink()
    loaded = registry.load(project / ".claude" / "agents.toml")
    out = registry.render(loaded, lambda s: registry.agent_definitions(s.cwd, env))
    assert "| `api-worker` | `test-*` | — | no definition found |" in out


# --- live status ----------------------------------------------------------------

STATUS_REGISTRY = """
version = 1
project = "example"

[[session]]
name = "coordinator"
role = "plans"
cwd = "/work/example-project"
policy = "ensure"
start = "x"

[[session]]
name = "api-worker"
role = "builds"
cwd = "/work/example-project/services/api"
policy = "ensure"
start = "x"

[[session]]
name = "docs-writer"
role = "writes"
cwd = "/work/example-project/docs"
policy = "verify"
start = "x"

[[session]]
name = "release-manager"
role = "releases"
cwd = "/work/example-project"
policy = "verify"
start = "x"

[[session]]
name = "notes-keeper"
role = "notes"
cwd = "/work/example-project"
policy = "manual"
start = "x"
"""


def fixture_runner(argv: Sequence[str], timeout: float) -> tuple[int, str]:
    assert list(argv) == ["claude", "agents", "--json"]
    return 0, FIXTURE.read_text(encoding="utf-8")


def test_status_classifies_alive_missing_duplicate_and_undeclared(tmp_path: Path) -> None:
    """Rule: one live name → alive, none → missing, two → duplicate-name; extra → undeclared."""
    loaded = registry.load(write(tmp_path, STATUS_REGISTRY, rel="agents.toml"))
    report = registry.status(loaded, registry.live_sessions(fixture_runner))
    states = {row.name: row.state for row in report.sessions}
    assert states == {
        "coordinator": "alive",
        "api-worker": "duplicate-name",
        "docs-writer": "alive",
        "release-manager": "missing",
        "notes-keeper": "missing",
    }
    assert sorted(u.name for u in report.undeclared) == ["night-shift", "scratch"]
    assert report.failing == ["api-worker", "release-manager"]


def test_a_session_of_another_project_is_not_reported_as_undeclared(tmp_path: Path) -> None:
    """Rule (control): `reviewer` runs in another project's tree and belongs to its map."""
    loaded = registry.load(write(tmp_path, STATUS_REGISTRY, rel="agents.toml"))
    report = registry.status(loaded, registry.live_sessions(fixture_runner))
    assert "reviewer" not in {u.name for u in report.undeclared}


def test_a_missing_manual_session_does_not_fail() -> None:
    """Rule: `manual` is reported, never a failure; `verify` and `ensure` are."""
    for policy, failing in (("manual", False), ("verify", True), ("ensure", True)):
        row = registry.SessionStatus("x", policy, registry.STATE_MISSING)
        assert row.failing is failing


def _raises(exc: BaseException) -> registry.Runner:
    def run(argv: Sequence[str], timeout: float) -> tuple[int, str]:
        raise exc

    return run


@pytest.mark.parametrize(
    "runner",
    [
        _raises(FileNotFoundError("claude")),
        _raises(TimeoutError()),
        # A failed run that still printed a parseable (empty) list must not be
        # read as "nobody is alive" — the exit code is checked before stdout.
        lambda argv, timeout: (1, "[]"),
        lambda argv, timeout: (0, "not json"),
        lambda argv, timeout: (0, '{"sessions": []}'),
        lambda argv, timeout: (0, '[{"name": "coordinator"}]'),
        lambda argv, timeout: (0, '[{"name": 3, "cwd": "/w"}]'),
    ],
    ids=["no-binary", "timeout", "non-zero", "not-json", "not-a-list", "no-cwd", "name-not-str"],
)
def test_an_unreadable_live_view_is_unknown_never_missing(
    tmp_path: Path, runner: registry.Runner
) -> None:
    """Rule: when the live list cannot be read, nothing is reported missing and nothing fails."""
    loaded = registry.load(write(tmp_path, STATUS_REGISTRY, rel="agents.toml"))
    live = registry.live_sessions(runner)
    assert live.known is False and live.reason
    report = registry.status(loaded, live)
    assert {row.state for row in report.sessions} == {"unknown"}
    assert report.failing == []


def test_the_live_call_is_time_boxed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a hung `claude` costs at most the timeout, then reads as unknown."""
    fake = _fake_claude(tmp_path, "exec sleep 5")
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    live = registry.live_sessions(timeout=0.3)
    assert live.known is False and "did not answer" in live.reason


def _fake_claude(tmp_path: Path, body: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / "claude"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def test_cli_status_exits_7_on_a_failing_session_2_on_unknown_0_when_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the exit code is the gate — 7 findings, 2 could-not-tell, 0 all up."""
    path = write(tmp_path, STATUS_REGISTRY, rel="agents.toml")
    bin_dir = _fake_claude(tmp_path, f"cat '{FIXTURE}'")
    runner = CliRunner()
    with_fake = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    monkeypatch.setenv("PATH", with_fake)
    result = runner.invoke(app, ["registry", "status", str(path), "--json"])
    assert result.exit_code == 7, result.output
    data = json.loads(result.output)["data"]
    assert data["failing"] == ["api-worker", "release-manager"]

    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    result = runner.invoke(app, ["registry", "status", str(path)])
    assert result.exit_code == 2, result.output
    assert "not installed" in result.output

    clean = STATUS_REGISTRY.split("[[session]]")
    only_alive = clean[0] + "[[session]]" + clean[1] + "[[session]]" + clean[3]
    clean_path = write(tmp_path, only_alive, rel="clean.toml")
    monkeypatch.setenv("PATH", with_fake)
    result = runner.invoke(app, ["registry", "status", str(clean_path)])
    assert result.exit_code == 0, result.output


# --- context --------------------------------------------------------------------


def test_context_identifies_the_session_by_id_then_title_then_cwd(tmp_path: Path) -> None:
    """Rule: the strongest evidence wins, and the basis is stated so a reader can doubt it."""
    loaded = registry.load(write(tmp_path, STATUS_REGISTRY, rel="agents.toml"))
    live = registry.live_sessions(fixture_runner)
    by_id = registry.identify(
        loaded,
        cwd=Path("/elsewhere"),
        session_id="00000000-0000-4000-8000-000000000003",
        live=live,
    )
    assert (by_id.name, "session id" in by_id.basis) == ("docs-writer", True)
    by_title = registry.identify(loaded, cwd=Path("/elsewhere"), session_title="api-worker")
    assert by_title.name == "api-worker"
    by_cwd = registry.identify(loaded, cwd=Path("/work/example-project/services/api/src"))
    assert by_cwd.name == "api-worker"  # deepest declared cwd, not the project root
    nowhere = registry.identify(loaded, cwd=Path("/elsewhere"))
    assert nowhere.name is None


def test_a_cwd_shared_by_several_sessions_is_ambiguous_not_picked(tmp_path: Path) -> None:
    """Rule: guessing between two sessions hands this one somebody else's rules."""
    loaded = registry.load(write(tmp_path, STATUS_REGISTRY, rel="agents.toml"))
    found = registry.identify(loaded, cwd=Path("/work/example-project"))
    assert found.name is None
    assert found.candidates == ("coordinator", "notes-keeper", "release-manager")


def test_context_is_capped_in_lines_and_line_length(tmp_path: Path) -> None:
    """Rule: the injected block stays ≤ 60 lines however large the registry grows."""
    sessions = "".join(
        f'\n[[session]]\nname = "s{i}"\nrole = "{"r" * 400}"\ncwd = "/w/{i}"\n'
        f'policy = "manual"\nstart = "x"\n'
        for i in range(200)
    )
    loaded = registry.load(write(tmp_path, f'version = 1\nproject = "big"\n{sessions}'))
    report = registry.status(loaded, registry.live_sessions(fixture_runner))
    text = registry.context(loaded, report, registry.identify(loaded, cwd=Path("/w/7")))
    lines = text.splitlines()
    assert len(lines) <= registry.CONTEXT_MAX_LINES
    assert max(len(line) for line in lines) <= registry.CONTEXT_MAX_LINE_CHARS
    assert "more session(s)" in text
    for rule in registry.HANDOFF_CONVENTION:  # survives truncation, and is never clipped
        assert rule in lines
    assert 'probably "s7"' in text


def test_context_carries_my_rules_the_map_and_the_live_state(tmp_path: Path) -> None:
    """Rule: the block says who I am, what I own and must never do, and who is up."""
    project, env = _make_project(tmp_path)
    loaded = registry.load(project / ".claude" / "agents.toml")
    live = registry.LiveView(
        True, "stub", (registry.LiveSession("coordinator", str(project), "id-1", None, None),)
    )
    me = registry.identify(loaded, cwd=project, session_id="id-1", live=live)
    text = registry.context(
        loaded,
        registry.status(loaded, live),
        me,
        registry.agent_definitions(project, env),
    )
    assert 'probably "coordinator"' in text
    assert "It never: writes feature code; merges to the default branch" in text
    assert "- api-worker [verify, missing]" in text
    assert "- coordinator [ensure, alive]" in text
    assert "repo-auditor" in text and "agent-toolkit:research-analyst" in text


def test_context_says_unknown_when_live_status_is_unknown(tmp_path: Path) -> None:
    """Rule: the session is told the live view is unknown, not that everyone is down."""
    loaded = registry.load(write(tmp_path, STATUS_REGISTRY, rel="agents.toml"))
    live = registry.live_sessions(_raises(FileNotFoundError()))
    text = registry.context(
        loaded, registry.status(loaded, live), registry.identify(loaded, cwd=tmp_path)
    )
    assert "Live status: unknown" in text
    assert "missing]" not in text


# --- the SessionStart hook --------------------------------------------------------


def _run_hook(
    tmp_path: Path, stdin: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    bin_dir = _fake_claude(tmp_path, f"cat '{FIXTURE}'")
    env = {
        "PATH": f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "HOME": str(tmp_path / "home"),
        "CLAUDE_CONFIG_DIR": str(tmp_path / "config"),
        **(extra_env or {}),
    }
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=30,
        check=False,
    )


def test_hook_emits_nothing_when_the_project_has_no_registry(tmp_path: Path) -> None:
    """Rule: a project without a registry pays nothing — no output, exit 0."""
    project = tmp_path / "plain"
    project.mkdir()
    done = _run_hook(tmp_path, json.dumps({"cwd": str(project), "session_id": "x"}))
    assert (done.returncode, done.stdout) == (0, "")


def test_hook_emits_session_start_context_as_valid_json(tmp_path: Path) -> None:
    """Rule: the output is the documented `hookSpecificOutput.additionalContext` shape."""
    project, _ = _make_project(tmp_path)
    deep = project / "services" / "api" / "src"
    deep.mkdir()
    done = _run_hook(
        tmp_path, json.dumps({"cwd": str(deep), "session_id": "x", "source": "startup"})
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    text = out["hookSpecificOutput"]["additionalContext"]
    assert 'probably "api-worker"' in text
    assert len(text.splitlines()) <= registry.CONTEXT_MAX_LINES
    assert len(text) < 10_000  # Claude Code's per-field cap


def test_hook_honours_the_env_var_and_reports_a_missing_file(tmp_path: Path) -> None:
    """Rule: AGENT_REGISTRY_FILE set to a missing file is said, not silently replaced."""
    done = _run_hook(
        tmp_path,
        json.dumps({"cwd": str(tmp_path)}),
        {registry.ENV_FILE: str(tmp_path / "nope.toml")},
    )
    assert done.returncode == 0
    text = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "no registry at" in text


def test_hook_reports_an_invalid_registry_and_still_exits_0(tmp_path: Path) -> None:
    """Rule: a broken map never blocks a session start, and the session learns it is broken."""
    write(tmp_path, VALID.replace('["beta"]', '["gamma"]'))
    done = _run_hook(tmp_path, json.dumps({"cwd": str(tmp_path)}))
    assert done.returncode == 0
    text = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "not a valid registry" in text and "gamma" in text


def test_hook_survives_garbage_on_stdin(tmp_path: Path) -> None:
    """Rule: unparseable hook input falls back to the process cwd and never raises."""
    done = _run_hook(tmp_path, "{not json")
    assert done.returncode == 0
    assert done.stdout == ""  # tmp_path has no registry


def test_the_plugin_declares_the_hook_with_a_short_timeout() -> None:
    """Rule: hooks.json wires SessionStart to the shipped script, time-boxed and never failing."""
    config = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    (entry,) = config["hooks"]["SessionStart"]
    (hook,) = entry["hooks"]
    assert "hooks/session_start.py" in hook["command"] and "|| true" in hook["command"]
    assert hook["timeout"] <= 10
    assert HOOK.is_file()


def test_the_registry_module_imports_only_the_standard_library() -> None:
    """Rule: the hook runs on the machine's python3 with no virtualenv, so no third-party import."""
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import agentctl.registry; "
        "bad = [m for m in ('typer', 'mcp', 'click') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, str(PLUGIN / "src")], capture_output=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_mcp_tools_are_server_and_pattern() -> None:
    """Rule: `server:pattern`, so a server serving a profile knows which entries are its own."""
    good = VALID.replace(
        'handoff_to = ["beta"]',
        'handoff_to = ["beta"]\nmcp_tools = ["ops:db_*", "ops:code_grep"]',
    )
    assert errors_for(good) == []
    bad = VALID.replace(
        'handoff_to = ["beta"]', 'handoff_to = ["beta"]\nmcp_tools = ["db_*", "ops:"]'
    )
    errors = errors_for(bad)
    assert len([e for e in errors if "mcp_tools" in e]) == 2


def test_mcp_tools_reach_the_session(tmp_path: Path) -> None:
    """Control: a valid list is loaded, not just accepted."""
    from agentctl import registry

    path = write(
        tmp_path,
        VALID.replace('handoff_to = ["beta"]', 'handoff_to = ["beta"]\nmcp_tools = ["ops:db_*"]'),
    )
    loaded = registry.load(path)
    alpha = next(s for s in loaded.sessions if s.name == "alpha")
    assert alpha.mcp_tools == ("ops:db_*",)


def test_a_plugin_server_and_fnmatch_negation_are_valid() -> None:
    """Rule: the server is everything before the last colon; `[!w]*` is fnmatch too."""
    entries = '["plugin:kit:ctl:repo_*", "ops:[!w]*"]'
    text = VALID.replace('handoff_to = ["beta"]', f'handoff_to = ["beta"]\nmcp_tools = {entries}')
    assert errors_for(text) == []


def test_a_trailing_newline_or_a_duplicate_is_reported() -> None:
    """Rule: an entry ending in a newline matches nothing a server compares; a repeat is a typo."""
    entries = '["ops:db_*\\n", "ops:x", "ops:x"]'
    text = VALID.replace('handoff_to = ["beta"]', f'handoff_to = ["beta"]\nmcp_tools = {entries}')
    errors = [e for e in errors_for(text) if "mcp_tools" in e]
    assert len(errors) == 2 and any("twice" in e for e in errors)
