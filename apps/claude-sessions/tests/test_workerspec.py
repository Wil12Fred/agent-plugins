"""A worker declared wrong is refused where it is declared, naming the key."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError

from claude_sessions import workerspec
from claude_sessions.runtime import RUNTIME
from claude_sessions.workerspec import ClaudeWorker


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(workerspec.shutil, "which", lambda _b: "/usr/bin/tmux")
    path = tmp_path / "project"
    path.mkdir()
    return path


def parse(project: Path, **keys: Any) -> ClaudeWorker:
    raw = {"session": "support-worker", "cwd": str(project), **keys}
    raw = {k: v for k, v in raw.items() if v is not None}
    return RUNTIME.parse(raw, "here")[0]


def test_a_valid_worker_parses_with_its_launch_flags(project: Path) -> None:
    settings = project / "s.json"
    settings.write_text("{}")
    found = parse(
        project, permission_mode="dontAsk", settings=str(settings), setting_sources="project"
    )
    assert found.launch_flags() == [
        "--name",
        "support-worker",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--setting-sources",
        "project",
        "--settings",
        str(settings),
    ]
    assert RUNTIME.summary(found)["launch"] == found.launch_flags()


@pytest.mark.parametrize(
    ("key", "option"),
    [
        ("settings", "--settings"),
        ("instructions_file", "--append-system-prompt-file"),
        ("mcp_config", "--mcp-config"),
    ],
)
def test_a_file_key_is_passed_on_and_must_exist_and_be_absolute(
    project: Path, key: str, option: str
) -> None:
    """Rule: a worker started without the settings that restrict it is the silent failure."""
    file = project / "f.json"
    file.write_text("{}")
    assert parse(project, **{key: str(file)}).launch_options()[option] == str(file)
    with pytest.raises(ConfigError, match=f"here: key '{key}' — .* does not exist"):
        parse(project, **{key: str(project / "missing")})
    with pytest.raises(ConfigError, match="absolute"):
        parse(project, **{key: "f.json"})


def test_an_explicit_mcp_config_is_the_only_one_loaded(project: Path) -> None:
    """Rule: a worker that names its MCP servers gets those and not the account's connectors
    (14k tokens of them loaded into a worker). Control: without the key, no flag."""
    mcp = project / "mcp.json"
    mcp.write_text("{}")
    assert "--strict-mcp-config" in parse(project, mcp_config=str(mcp)).launch_flags()
    assert "--strict-mcp-config" not in parse(project).launch_flags()


def test_bare_and_remote_control_add_their_flags_and_must_be_boolean(project: Path) -> None:
    """Rule: a worker under --setting-sources project never reads the user-level
    remoteControlAtStartup, so it is launched reachable by flag, named after the session."""
    flags = parse(project, bare=True, remote_control=True).launch_flags()
    assert "--bare" in flags and flags[-2:] == ["--remote-control", "support-worker"]
    plain = parse(project).launch_flags()
    assert "--bare" not in plain and "--remote-control" not in plain
    for key in ("bare", "remote_control"):
        with pytest.raises(ConfigError, match=key):
            parse(project, **{key: "yes"})


@pytest.mark.parametrize("mode", sorted(workerspec.PERMISSION_MODES))
def test_every_permission_mode_is_accepted(project: Path, mode: str) -> None:
    assert parse(project, permission_mode=mode).permission_mode == mode


@pytest.mark.parametrize("mode", ["default", "dontask", "yolo", "", 3])
def test_an_unknown_permission_mode_is_refused(project: Path, mode: Any) -> None:
    """Rule: `claude --permission-mode` would reject it at the first prompt, not at startup."""
    with pytest.raises(ConfigError, match="permission_mode"):
        parse(project, permission_mode=mode)


def test_permission_prompts_defaults_to_none_only_under_dont_ask(project: Path) -> None:
    """Rule: under dontAsk nothing may wait on a person, so prompts default to `none`; other
    modes pass no flag unless asked, and an explicit value always wins."""
    assert parse(project, permission_mode="dontAsk").prompts == "none"
    assert parse(project).prompts is None
    assert parse(project, permission_mode="dontAsk", permission_prompts="host").prompts == "host"
    with pytest.raises(ConfigError, match="permission_prompts"):
        parse(project, permission_prompts="nobody")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("project", ("project",)),
        ("project, local", ("project", "local")),
        (["local", "project", "local"], ("local", "project")),
    ],
)
def test_setting_sources_accepts_a_list_or_a_comma_string(
    project: Path, value: Any, expected: tuple[str, ...]
) -> None:
    found = parse(project, setting_sources=value)
    assert found.launch_options()["--setting-sources"] == ",".join(expected)
    assert "--setting-sources" not in parse(project).launch_options()


@pytest.mark.parametrize("value", ["", "users", "project,global", [], 3])
def test_an_invalid_setting_source_is_refused(project: Path, value: Any) -> None:
    """Rule: allow-lists merge across sources; a typo that dropped the restriction silently
    would let a user-level `Bash(*)` through."""
    with pytest.raises(ConfigError, match="setting_sources"):
        parse(project, setting_sources=value)


@pytest.mark.parametrize("key", ["session", "cwd"])
def test_a_missing_required_key_is_refused_naming_it(project: Path, key: str) -> None:
    with pytest.raises(ConfigError, match=f"here: missing required key '{key}'"):
        parse(project, **{key: None})


def test_a_cwd_must_be_a_directory(project: Path) -> None:
    with pytest.raises(ConfigError, match="is not a directory"):
        parse(project, cwd=str(project / "nope"))


def test_terminal_defaults_to_tmux_and_only_takes_tmux_or_background(project: Path) -> None:
    assert parse(project).terminal == "tmux"
    assert parse(project, terminal="background").terminal == "background"
    for bad in ("vscode", "konsole", ""):
        with pytest.raises(ConfigError, match="'terminal'"):
            parse(project, terminal=bad)


def test_a_tmux_worker_needs_tmux_and_a_name_tmux_can_use(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: refuse at startup rather than fail at the first prompt."""
    with pytest.raises(ConfigError, match="tmux cannot name"):
        parse(project, session="a.b")
    assert parse(project, session="a.b", terminal="background")
    monkeypatch.setattr(workerspec.shutil, "which", lambda _b: None)
    with pytest.raises(ConfigError, match="tmux is not installed"):
        parse(project)
    assert parse(project, terminal="background")


def test_an_unknown_key_is_a_warning_not_a_refusal(project: Path) -> None:
    raw = {"session": "w", "cwd": str(project), "permision_mode": "dontAsk"}
    _, warnings = RUNTIME.parse(raw, "here")
    assert warnings == ["here: unknown key 'permision_mode' ignored"]
    assert RUNTIME.parse({"session": "w", "cwd": str(project)}, "here")[1] == []


def test_only_declarations_that_launch_alike_may_share_a_worker(project: Path) -> None:
    """Rule: one worker has one mode; two declarations disagreeing would relaunch it for ever."""
    one = parse(project)
    assert RUNTIME.same(one, parse(project))
    for change in ({"permission_mode": "plan"}, {"bare": True}, {"terminal": "background"}):
        assert not RUNTIME.same(one, parse(project, **change))


def test_the_configured_model_is_a_launch_option(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "--model" not in parse(project).launch_flags()
    monkeypatch.setenv("CLAUDE_SESSIONS_WORKER_MODEL", "opus")
    assert parse(project).launch_options()["--model"] == "opus"


def test_keys_are_the_ones_the_parser_reads(project: Path) -> None:
    """Contract: a session manager splits its own keys from these, so the set must be exact."""
    assert RUNTIME.keys() == {
        "session",
        "cwd",
        "terminal",
        "permission_mode",
        "permission_prompts",
        "settings",
        "instructions_file",
        "mcp_config",
        "plugin_dirs",
        "setting_sources",
        "remote_control",
        "bare",
        "agent",
        "mcp_servers",
        "backend",
        "model",
        "tools",
        "restricted",
        "disable_slash_commands",
        "add_dirs",
    }


def test_a_headless_worker_may_name_its_model(project: Path) -> None:
    raw = {"session": "s", "cwd": str(project), "terminal": "headless", "model": "haiku"}
    spec, _ = workerspec.parse(raw, "test")
    flags = spec.headless_flags()
    assert flags[flags.index("--model") + 1] == "haiku"
    with pytest.raises(ConfigError, match="applies to a headless worker"):
        workerspec.parse({**raw, "terminal": "background"}, "test")


def test_models_are_the_documented_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    from claude_sessions import runtime

    monkeypatch.setattr(runtime.shutil, "which", lambda name: None)
    rows = RUNTIME.models({})
    assert [r["id"] for r in rows] == ["sonnet", "opus", "haiku"]
    assert not rows[0]["available"] and "not installed" in rows[0]["reason"]
    assert RUNTIME.model_key == "model"


def _plugin(root: Path, name: str) -> Path:
    path = root / name
    (path / ".claude-plugin").mkdir(parents=True)
    (path / ".claude-plugin" / "plugin.json").write_text(f'{{"name": "{name}"}}')
    return path


def test_rule_plugin_dirs_load_each_plugin_for_this_worker_only(project: Path) -> None:
    """Rule: a worker gets its channel's and session manager's plugins without a user-wide
    install — one ``--plugin-dir`` per directory, in order."""
    one, two = _plugin(project.parent, "a"), _plugin(project.parent, "b")
    flags = parse(project, plugin_dirs=[str(two), str(one)]).launch_flags()
    i = flags.index("--plugin-dir")
    assert flags[i : i + 4] == [
        "--plugin-dir",
        str(one.resolve()),
        "--plugin-dir",
        str(two.resolve()),
    ]
    assert "--plugin-dir" not in parse(project).launch_flags()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("not-a-list", "list of absolute"),
        (["relative/dir"], "absolute"),
        (["/nonexistent"], "not a plugin"),
    ],
)
def test_a_plugin_dir_that_is_not_a_plugin_is_refused(
    project: Path, value: Any, expected: str
) -> None:
    """Rule: a worker silently started without its plugin would answer without its rules."""
    with pytest.raises(ConfigError, match=expected):
        parse(project, plugin_dirs=value)


def test_declarations_with_different_plugins_are_different_workers(project: Path) -> None:
    """Rule: same as the mode — two declarations that load different plugins disagree."""
    one = _plugin(project.parent, "a")
    assert not RUNTIME.same(parse(project), parse(project, plugin_dirs=[str(one)]))


def test_a_plugin_without_a_manifest_but_with_a_component_is_accepted(project: Path) -> None:
    """Claude Code finds a plugin's parts in their default folders; the manifest is optional."""
    hooks_only = project.parent / "hooks-only"
    (hooks_only / "hooks").mkdir(parents=True)
    assert parse(project, plugin_dirs=[str(hooks_only)]).plugin_dirs == (hooks_only.resolve(),)


def test_bare_with_plugins_warns_that_their_hooks_will_not_run(project: Path) -> None:
    """Rule: claude --bare skips plugin hooks; a hook that enforces something would silently not."""
    one = _plugin(project.parent, "a")
    raw = {"session": "w", "cwd": str(project), "bare": True, "plugin_dirs": [str(one)]}
    assert any("skips the hooks" in w for w in RUNTIME.parse(raw, "here")[1])


# --- launching as an agent profile -------------------------------------------------------------


def _profile(root: Path, extra: str = "") -> Path:
    folder = root / "agents" / "reviewer"
    folder.mkdir(parents=True)
    (folder / "agent.toml").write_text(
        'name = "reviewer"\ndescription = "Reviews changes."\nskills = ["review"]\n'
        'mcp_servers = ["tracker"]\n'
        '[claude]\nmodel = "opus"\ntools = ["Read", "mcp__tracker__*"]\n'
        'disallowed_tools = ["Edit"]\n' + extra
    )
    (folder / "prompt.md").write_text("You review merge requests.")
    return folder


def test_rule_an_agent_worker_is_launched_with_its_profile_not_written_files(
    project: Path,
) -> None:
    """Rule: the profile reaches Claude Code as `--agents <JSON> --agent <name>`; nothing is
    written into `.claude/agents`, so the project keeps one neutral definition."""
    folder = _profile(project)
    spec, warnings = workerspec.parse(
        {
            "session": "reviewer-1",
            "cwd": str(project),
            "agent": str(folder),
            "mcp_servers": {"tracker": "http://127.0.0.1:1/mcp"},
        },
        "w",
    )
    flags = spec.launch_flags()
    assert flags[flags.index("--agent") + 1] == "reviewer"
    body = json.loads(flags[flags.index("--agents") + 1])["reviewer"]
    assert body["prompt"] == "You review merge requests." and body["model"] == "opus"
    assert body["tools"] == ["Read", "mcp__tracker__*"] and body["disallowedTools"] == ["Edit"]
    assert body["skills"] == ["review"]
    assert body["mcpServers"] == [{"tracker": {"type": "http", "url": "http://127.0.0.1:1/mcp"}}]
    assert flags[flags.index("--name") + 1] == "reviewer-1" and warnings == []
    assert not (project / ".claude" / "agents").exists()


def test_rule_the_permission_mode_stays_the_workers(project: Path) -> None:
    """Rule: Claude Code ignores an agent's permissionMode in the main session (measured on
    2.1.337), so the worker's own mode is passed and the profile never carries one."""
    spec, _ = workerspec.parse(
        {
            "session": "r",
            "cwd": str(project),
            "agent": str(_profile(project)),
            "mcp_servers": {"tracker": "http://t/mcp"},
            "permission_mode": "dontAsk",
        },
        "w",
    )
    flags = spec.launch_flags()
    assert flags[flags.index("--permission-mode") + 1] == "dontAsk"
    assert "permissionMode" not in flags[flags.index("--agents") + 1]


def test_rule_an_unmapped_capability_refuses_to_start(project: Path) -> None:
    """Rule: a worker started without the server its agent was written for would answer as if
    that server were empty; the capability is named instead."""
    with pytest.raises(ConfigError, match="tracker"):
        workerspec.parse(
            {"session": "r", "cwd": str(project), "agent": str(_profile(project))}, "w"
        )


def test_a_key_claude_does_not_translate_is_reported(project: Path) -> None:
    """A `[claude]` key the engine does not apply is a warning, never a silent drop."""
    folder = _profile(project, extra='sandbox = "read-only"\n')
    _, warnings = workerspec.parse(
        {
            "session": "r",
            "cwd": str(project),
            "agent": str(folder),
            "mcp_servers": {"tracker": "http://t/mcp"},
        },
        "w",
    )
    assert any("sandbox" in w for w in warnings)


def test_hooks_come_from_a_json_file_in_the_profile(project: Path) -> None:
    folder = _profile(project, extra='hooks = "hooks.json"\n')
    (folder / "hooks.json").write_text(
        '{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", '
        '"command": "true"}]}]}}'
    )
    spec, _ = workerspec.parse(
        {
            "session": "r",
            "cwd": str(project),
            "agent": str(folder),
            "mcp_servers": {"tracker": "http://t/mcp"},
        },
        "w",
    )
    flags = spec.launch_flags()
    body = json.loads(flags[flags.index("--agents") + 1])["reviewer"]
    assert list(body["hooks"]) == ["PreToolUse"]


def test_a_changed_profile_is_a_different_launch(project: Path) -> None:
    """The relaunch check compares launch options, so an edited prompt is caught."""
    folder = _profile(project)
    raw = {
        "session": "r",
        "cwd": str(project),
        "agent": str(folder),
        "mcp_servers": {"tracker": "http://t/mcp"},
    }
    before, _ = workerspec.parse(raw, "w")
    (folder / "prompt.md").write_text("You review, carefully.")
    after, _ = workerspec.parse(raw, "w")
    assert not before.same(after)


def test_rule_an_agent_worker_runs_with_strict_mcp_and_a_short_summary(project: Path) -> None:
    """Rule: an agent worker loads only the servers its profile and mcp_config name
    (`--strict-mcp-config`), and its summary shows the agent, not the whole prompt."""
    spec, _ = workerspec.parse(
        {
            "session": "r",
            "cwd": str(project),
            "agent": str(_profile(project)),
            "mcp_servers": {"tracker": "http://t/mcp"},
        },
        "w",
    )
    assert "--strict-mcp-config" in spec.launch_flags()
    launch = spec.summary()["launch"]
    assert "<agent reviewer>" in launch and not any("You review" in f for f in launch)


def test_rule_an_agents_own_settings_file_is_used_unless_the_worker_names_one(
    project: Path,
) -> None:
    """Rule: an agent's permission rules live in its folder (settings.json) and reach the
    launch as --settings; a worker's explicit `settings` wins. Control: no file, no flag."""
    folder = _profile(project)
    raw = {
        "session": "r",
        "cwd": str(project),
        "agent": str(folder),
        "mcp_servers": {"tracker": "http://t/mcp"},
    }
    spec, _ = workerspec.parse(raw, "w")
    assert "--settings" not in spec.launch_flags()
    (folder / "settings.json").write_text("{}")
    spec, _ = workerspec.parse(raw, "w")
    flags = spec.launch_flags()
    assert flags[flags.index("--settings") + 1] == str(folder / "settings.json")
    other = project / "other.json"
    other.write_text("{}")
    spec, _ = workerspec.parse({**raw, "settings": str(other)}, "w")
    flags = spec.launch_flags()
    assert flags[flags.index("--settings") + 1] == str(other)


def test_rule_tools_is_an_allow_list_of_built_ins_and_empty_means_none(project: Path) -> None:
    """Rule: a session that must reach nothing outside it (a learner's tutor) is given no
    built-in tool by name, so a tool a later Claude Code adds is not given either: ``tools =
    []`` is ``--tools ""``. Control: unset, no ``--tools`` at all (Claude Code's default set)."""
    headless = {"terminal": "headless", "model": "haiku"}
    none = parse(project, tools=[], **headless)
    assert none.tools == ()
    flags = none.headless_flags()
    assert flags[flags.index("--tools") + 1] == ""
    assert none.launch_options()["--tools"] == ""
    some = parse(project, tools=["Read", "Grep", "Read"], **headless)
    assert some.launch_options()["--tools"] == "Read,Grep"
    plain = parse(project, **headless)
    assert plain.tools is None
    assert "--tools" not in plain.headless_flags() and "--tools" not in plain.launch_flags()
    assert not parse(project, tools=[]).same(parse(project))


@pytest.mark.parametrize(
    "value", ["", "Read", [1], ["Bash(git *)"], ["mcp__study-tutor__x"], {"Read": True}]
)
def test_a_tools_key_of_the_wrong_shape_is_refused_naming_where(project: Path, value: Any) -> None:
    with pytest.raises(ConfigError, match="here: key 'tools'"):
        parse(project, tools=value)


def test_restricted_and_no_slash_commands_add_their_flags_and_must_be_boolean(
    project: Path,
) -> None:
    """Rule: ``restricted`` is Claude Code's ``--restricted`` (no command-running tools, no
    settings files but ``--settings``, no cross-session socket); ``disable_slash_commands``
    drops skills and commands. Both on every launch, headless included. Control: unset, none."""
    headless = {"terminal": "headless", "model": "haiku"}
    spec = parse(project, restricted=True, disable_slash_commands=True, **headless)
    for flags in (spec.headless_flags(), spec.launch_flags()):
        assert "--restricted" in flags and "--disable-slash-commands" in flags
    plain = parse(project, **headless).headless_flags()
    assert "--restricted" not in plain and "--disable-slash-commands" not in plain
    assert not parse(project, restricted=True).same(parse(project))
    for key in ("restricted", "disable_slash_commands"):
        with pytest.raises(ConfigError, match=f"here: key '{key}'"):
            parse(project, **{key: "yes"})


def test_add_dirs_are_where_the_file_tools_reach_and_must_be_absolute(project: Path) -> None:
    """Rule: a restricted session that looks at what a person attached (``@path``, read by
    ``Read``) reaches that folder and its cwd alone: ``--add-dir`` per folder, ``~`` expanded,
    on every launch. Control: unset, no ``--add-dir``."""
    headless = {"terminal": "headless", "model": "haiku"}
    spec = parse(project, add_dirs=["~/attached", "/srv/files", "/srv/files"], **headless)
    flags = spec.headless_flags()
    assert [flags[i + 1] for i, f in enumerate(flags) if f == "--add-dir"] == [
        str(Path("~/attached").expanduser()),
        "/srv/files",
    ]
    assert "--add-dir" in spec.launch_flags()
    assert "--add-dir" not in parse(project, **headless).headless_flags()
    assert not spec.same(parse(project, **headless))
    for wrong in ("/srv/files", ["files"], [3]):
        with pytest.raises(ConfigError, match="here: key 'add_dirs'"):
            parse(project, add_dirs=wrong)
