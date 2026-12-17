"""Each commit names its spec, and a protected branch waits for the specs that must be done.

Everything runs in a throwaway repository with the real git, because every failure this guards
against was git's behaviour and not ours: which lines it reads as trailers, which commands run a
hook, what `--amend` shows one.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from agentctl import commits
from agentctl.errors import ConfigError, NotFoundError, ValidationError

RULES = r"""
[commits]
protected = ["main"]

[commits.done]
exempt = ["specs/**", "plans/**"]

[[commits.spec]]
name = "feature"
id = '[a-z][a-z-]+'
file = "specs/{id}/README.md"
state = '^Status: \**(?P<state>[a-z][a-z ]*[a-z])'
done = ["implemented"]
removed_is_done = true

[[commits.spec]]
name = "step"
id = '(?P<plan>P\d+)\.\d+'
file = "plans/{plan}-*.md"
state = '^\| {id} \| (?P<state>[^|]+?) \|'
done = ["Done"]
"""


class Sandbox:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "A")
        self.git("config", "user.email", "a@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args: str, ok: bool = True, **env: str) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(
            ["git", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "GIT_EDITOR": "true", **env},
        )
        assert not ok or done.returncode == 0, done.stderr
        return done

    def write(self, path: str, text: str) -> None:
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)
        self.git("add", "-A")

    def commit(self, message: str, *args: str) -> str:
        self.git("commit", "-q", "--allow-empty", "-m", message, *args)
        return self.git("rev-parse", "HEAD").stdout.strip()

    @property
    def repo(self) -> commits.Repo:
        return commits.Repo(self.root)

    def message(self, text: str) -> list[str]:
        return commits.check_message(self.repo, text)

    def range(self, base: str = "base", tip: str = "HEAD") -> tuple[str, ...]:
        return commits.check_range(self.repo, base, tip).problems


@pytest.fixture(autouse=True)
def _only_this_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """The machine's git settings stay out, and so does a repository whose hook runs the tests."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


@pytest.fixture
def box(tmp_path: Path) -> Sandbox:
    made = Sandbox(tmp_path / "repo")
    made.write(".agent-rules.toml", RULES)
    made.write("specs/search/README.md", "# Search\n\nStatus: in progress\n")
    made.write("plans/P1-move.md", "| P1.1 | Done |\n| P1.2 | Open |\n")
    made.commit("chore: start\n\nSpec: none (the repository begins)")
    made.write("notes.md", "x")
    made.commit("docs: notes\n\nSpec: none (no spec covers notes)")
    made.git("tag", "base")
    return made


# The message


@pytest.mark.parametrize(
    "text",
    [
        "feat(api): x\n\nSpec: search",
        "feat!: x\n\nWhy.\n\nCo-Authored-By: A <a@example.invalid>\nSpec: search\nSpec: P1.2",
        "fix: a typo\n\nSpec: none (a typo in a comment)",
        "fix: x\n\nBefore:\n\n---\nAfter.\n\nSpec: search",
        "feat: x\n\nSpec: search\n\n# a comment of git's\n# ------ >8 ------\n",
    ],
)
def test_a_message_that_names_its_spec_passes(box: Sandbox, text: str) -> None:
    """Rule (control): the shapes the guide shows are accepted."""
    assert box.message(text) == []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("feat: x", "add `Spec: <id>`"),
        ("feat: x\n\nSpec: nothing-such", "no such spec"),
        ("feat: x\n\nSpec: P1.9", "no such spec"),
        ("feat: x\n\nSpec: none", "no such spec"),
        ("feat: x\n\nSpec: none (     )", "no such spec"),
        ("added x\n\nSpec: search", "the subject must read"),
        ("feat: x\n\nSpec: search\nSpec-State: search done", "must read `<id> <old> -> <new>`"),
    ],
)
def test_a_message_that_does_not_is_refused(box: Sandbox, text: str, said: str) -> None:
    """Rule: no spec, a spec that does not exist, or no reason for having none."""
    assert any(said in problem for problem in box.message(text)), box.message(text)


@pytest.mark.parametrize(
    "text",
    [
        "feat: x\n\nSpec: search\n\nCo-Authored-By: A <a@example.invalid>",
        "feat: x\n\nSpec: search\nRefs #12",
    ],
)
def test_a_line_git_does_not_read_is_told_apart_from_a_missing_one(box: Sandbox, text: str) -> None:
    """Rule: the line is there and git ignores it; "add the line" would send a reader in circles."""
    assert any("does not read the `Spec:` line" in p for p in box.message(text))


def test_a_verbose_commit_is_judged_without_its_diff(box: Sandbox) -> None:
    """Rule: `git commit -v` puts the diff below a scissors line; it is not the message."""
    cut = "# ------------------------ >8 ------------------------\ndiff --git a b\n+Spec: other\n"
    assert box.message(f"feat: x\n\nSpec: search\n{cut}") == []


# A state that changes


def test_a_state_change_is_declared_and_the_exact_line_is_given(box: Sandbox) -> None:
    """Rule: the commit that changes a spec's state says so."""
    box.write("specs/search/README.md", "Status: **implemented** (today)\n")
    text = "feat: x\n\nSpec: search"
    line = "Spec-State: search in progress -> implemented"
    assert box.message(text) == [f"a spec changes state: add `{line}`"]
    assert box.message(f"{text}\n{line}") == []


def test_each_step_of_one_file_has_its_own_state(box: Sandbox) -> None:
    """Rule: only the step that moved is asked for, not its neighbours in the file."""
    box.write("plans/P1-move.md", "| P1.1 | Done |\n| P1.2 | Done |\n| P1.3 | Open |\n")
    asked = box.message("docs: x\n\nSpec: P1.2")
    assert [p.split("Spec-State: ")[1] for p in asked] == [
        "P1.2 Open -> Done`",
        "P1.3 new -> Open`",
    ]


def test_a_renamed_file_is_not_a_change_of_state(box: Sandbox) -> None:
    """Rule: a state belongs to the id, not to the path."""
    box.git("mv", "plans/P1-move.md", "plans/P1-the-move.md")
    assert box.message("docs: x\n\nSpec: P1.2") == []


def test_a_spec_that_takes_another_id_is_one_gone_and_one_new(box: Sandbox) -> None:
    """Rule: git shows a rename as its new path alone, and the spec that went away is a change."""
    box.git("mv", "specs/search", "specs/finding")
    asked = box.message("docs: x\n\nSpec: finding")
    assert [p.split("Spec-State: ")[1] for p in asked] == [
        "finding new -> in progress`",
        "search in progress -> removed`",
    ]


def test_what_is_staged_counts_and_not_what_is_on_disk(box: Sandbox) -> None:
    """Rule: the commit records the index; the file may have moved on since."""
    box.write("specs/search/README.md", "Status: implemented\n")
    (box.root / "specs/search/README.md").write_text("# Search\n\nStatus: in progress\n")
    assert any("-> implemented" in p for p in box.message("docs: x\n\nSpec: search"))


def test_an_id_may_be_written_in_another_case_than_its_file(box: Sandbox) -> None:
    """Rule: `ignore_case` is for folders whose files are `p4-...` for the task `P4`."""
    kind = """
[[commits.spec]]
name = "task"
id = '[A-Z]\\d'
file = "tasks/{id}-*.md"
state = '^State: (?P<state>.+)'
done = ["Done"]
"""
    box.write("tasks/p4-move.md", "State: Open\n")
    box.write(".agent-rules.toml", RULES + kind)
    assert any("no such spec" in p for p in box.message("docs: x\n\nSpec: P4"))
    box.write(".agent-rules.toml", RULES + kind + "ignore_case = true\n")
    assert box.message("docs: x\n\nSpec: P4\nSpec-State: P4 new -> Open") == []


def test_states_can_be_copied_without_claiming_the_work(box: Sandbox) -> None:
    """Rule: a commit that only syncs states names the changes and no spec, and may enter."""
    box.write("specs/search/README.md", "Status: postponed\n")
    box.commit(
        "docs: states copied\n\nSpec: none (copied from the tracker)\n"
        "Spec-State: search in progress -> postponed"
    )
    assert box.range() == ()


def test_an_amend_declares_the_change_its_commit_makes(box: Sandbox) -> None:
    """Rule: the hook sees an amend as the difference with the commit being replaced.

    Taken literally it would ask for `approved -> implemented`, which the push then refuses,
    because the commit that results goes from `in progress` to `implemented`.
    """
    box.write("specs/search/README.md", "Status: approved\n")
    box.commit("docs: x\n\nSpec: search\nSpec-State: search in progress -> approved")
    box.write("specs/search/README.md", "Status: implemented\n")
    text = "docs: x\n\nSpec: search\nSpec-State: search in progress -> implemented"
    assert box.message(text) == []
    box.commit(text, "--amend")
    assert box.range() == ()


def test_the_range_refuses_a_change_that_did_not_happen(box: Sandbox) -> None:
    """Rule: the hook cannot be exact about an amend, so the push is."""
    box.commit("docs: x\n\nSpec: search\nSpec-State: search in progress -> implemented")
    assert any("does not make that change" in p for p in box.range())


# What reaches a protected branch


def test_code_waits_for_its_spec_and_the_spec_itself_does_not(box: Sandbox) -> None:
    """Rule: `exempt` paths enter in any state; a commit with anything else waits."""
    box.write("specs/search/README.md", "Status: in progress\n\nMore.\n")
    box.commit("docs: more\n\nSpec: search")
    assert box.range() == ()
    box.write("app.py", "x = 1\n")
    box.commit("feat: x\n\nSpec: search")
    assert [p.split(": ", 1)[1] for p in box.range()] == ["spec search is `in progress`, not done"]


def test_the_state_that_counts_is_the_one_that_lands(box: Sandbox) -> None:
    """Rule: work done while a spec was open enters with the commit that finishes it."""
    box.write("app.py", "x = 1\n")
    box.commit("feat: x\n\nSpec: search")
    box.write("specs/search/README.md", "Status: implemented\n")
    box.commit("docs: done\n\nSpec: search\nSpec-State: search in progress -> implemented")
    assert box.range() == ()


def test_a_finished_step_enters_while_its_plan_goes_on(box: Sandbox) -> None:
    """Rule: the step is what is done or not, so a long plan does not hold a branch for weeks."""
    box.write("app.py", "x = 1\n")
    box.commit("feat: x\n\nSpec: P1.1")
    assert box.range() == ()
    box.write("app.py", "x = 2\n")
    box.commit("feat: y\n\nSpec: P1.2")
    assert len(box.range()) == 1


def test_a_deleted_spec_is_done_only_where_the_kind_says_so(box: Sandbox) -> None:
    """Rule: some repositories delete a spec when it lands; elsewhere a lost file proves nothing."""
    box.write("app.py", "x = 1\n")
    box.git("rm", "-q", "specs/search/README.md")
    box.commit("feat: x\n\nSpec: search\nSpec-State: search in progress -> removed")
    assert box.range() == ()
    box.git("rm", "-q", "plans/P1-move.md")
    box.write("app.py", "x = 2\n")
    box.commit(
        "feat: y\n\nSpec: P1.1\nSpec-State: P1.1 Done -> removed\nSpec-State: P1.2 Open -> removed"
    )
    assert any("P1.1 has no state" in p for p in box.range())


def test_without_the_table_no_state_blocks(box: Sandbox) -> None:
    """Rule: `[commits.done]` is a choice; a repository may want only the names."""
    rules = RULES.replace('[commits.done]\nexempt = ["specs/**", "plans/**"]\n', "")
    box.write(".agent-rules.toml", rules)
    box.commit("feat: x\n\nSpec: search")
    assert box.range() == ()


def test_an_empty_table_makes_every_path_wait(box: Sandbox) -> None:
    """Rule: with no exemption, a change to the spec alone waits too."""
    box.write(".agent-rules.toml", RULES.replace('exempt = ["specs/**", "plans/**"]', ""))
    box.write("specs/search/README.md", "Status: in progress\n\nMore.\n")
    box.commit("docs: more\n\nSpec: search")
    assert any("not done" in p for p in box.range())


def test_merges_pass_and_what_they_bring_is_checked(box: Sandbox) -> None:
    """Rule: a merge commit names no spec; the commits under it do."""
    box.git("switch", "-q", "-c", "topic")
    box.commit("no spec here")
    box.git("switch", "-q", "main")
    box.git("merge", "-q", "--no-ff", "-m", "Merge topic", "topic")
    found = box.range()
    assert found and not any("Merge" in p for p in found)
    assert {p.split(":")[0] for p in found} == {box.git("rev-parse", "topic").stdout[:8]}


def test_an_autosquash_commit_is_written_freely_and_does_not_land(box: Sandbox) -> None:
    """Rule: `fixup!` is a note to oneself: allowed while working, refused at the branch."""
    assert box.message("fixup! feat: x") == []
    box.commit("fixup! feat: x")
    assert any("still to be squashed" in p for p in box.range())


def test_a_first_commit_is_not_asked_for_the_states_it_brings(tmp_path: Path) -> None:
    """Rule: with nothing before it, no state changed."""
    box = Sandbox(tmp_path / "repo")
    box.write(".agent-rules.toml", RULES)
    box.write("specs/search/README.md", "Status: in progress\n")
    text = "chore: start\n\nSpec: none (the repository begins)"
    assert box.message(text) == []
    tip = box.commit(text)
    assert commits.check_range(box.repo, None, tip) == commits.Report(1, ())


def test_a_base_that_is_not_here_is_said(box: Sandbox) -> None:
    """Rule: a forced push over commits never fetched must not read as "nothing to check"."""
    with pytest.raises(NotFoundError, match="no commit"):
        box.range("1234567890" * 4)


# The push


def test_only_a_protected_branch_is_checked(box: Sandbox) -> None:
    """Rule: a working branch may be pushed at any time; a tag or a deletion is not our business."""
    base = box.git("rev-parse", "base").stdout.strip()
    tip = box.commit("no spec")
    zero = "0" * 40
    for ref in ("refs/heads/topic", "refs/tags/main"):
        assert commits.check_push(box.repo, [f"x {tip} {ref} {base}\n"]) == ([], [])
    assert commits.check_push(box.repo, [f"(delete) {zero} refs/heads/main {base}\n"]) == ([], [])
    notes, problems = commits.check_push(box.repo, [f"x {tip} refs/heads/main {base}\n"])
    assert notes == ["main: commits checked: 1"] and problems
    notes, problems = commits.check_push(box.repo, [f"x {tip} refs/heads/main {zero}\n"])
    assert "only its last commit" in notes[0] and problems


# The declaration


def test_a_repository_with_no_table_is_told_so(tmp_path: Path) -> None:
    """Rule: nothing is checked by a guess, and the message says what to add."""
    box = Sandbox(tmp_path / "repo")
    with pytest.raises(ConfigError, match=r"\[commits\]"):
        box.message("feat: x")


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ('protected = ["main"]', "", "`protected` is missing"),
        ('protected = ["main"]', 'protect = ["main"]', "unknown key protect"),
        ("(?P<state>[a-z][a-z ]*[a-z])", "([a-z]+)", "needs a"),
        ('done = ["Done"]', "", "`done` is missing"),
        ("plans/{plan}-*.md", "plans/{plans}-*.md", "no group of `id`"),
        (r"id = '[a-z][a-z-]+'", "id = '[a-z'", "not a regular expression"),
    ],
)
def test_a_declaration_with_a_mistake_is_refused(old: str, new: str, said: str) -> None:
    """Rule: a typo that turned a check off would look exactly like a clean history."""
    assert old in RULES
    with pytest.raises(ValidationError, match=said):
        commits.parse(RULES.replace(old, new, 1), "rules")


def test_one_id_in_two_files_is_refused(box: Sandbox) -> None:
    """Rule: with two states for one spec, neither is the answer."""
    box.write("plans/P1-copy.md", "| P1.2 | Done |\n")
    with pytest.raises(ValidationError, match="two files"):
        box.message("docs: x\n\nSpec: P1.2")


def test_specs_shows_what_the_patterns_find(box: Sandbox) -> None:
    """Rule: a pattern that matches nothing is visible before it is trusted."""
    found = commits.specs(box.repo, "HEAD")
    assert found["feature"] == {"search": commits.State("in progress", False)}
    assert {k: v.done for k, v in found["step"].items()} == {"P1.1": True, "P1.2": False}


# The hooks, run by git


@pytest.fixture
def hooked(box: Sandbox, monkeypatch: pytest.MonkeyPatch) -> Sandbox:
    runner = box.root.parent / "run.py"
    runner.write_text("from agentctl.cli import main\nmain()\n")
    monkeypatch.setenv("AGENTCTL", f"{sys.executable} {runner}")
    assert commits.install(box.repo) == {"commit-msg": "written", "pre-push": "written"}
    return box


def test_git_runs_both_hooks(hooked: Sandbox) -> None:
    """Rule: the installed hooks stop a real commit and a real push, and let good ones by."""
    remote = hooked.root.parent / "remote.git"
    hooked.git("init", "-q", "--bare", str(remote))
    hooked.git("remote", "add", "origin", str(remote))
    hooked.git("push", "-q", "origin", "main")
    refused = hooked.git("commit", "--allow-empty", "-m", "feat: x", ok=False)
    assert refused.returncode and "add `Spec: <id>`" in refused.stderr
    hooked.write("app.py", "x = 1\n")
    hooked.commit("feat: x\n\nSpec: search")
    stopped = hooked.git("push", "origin", "main", ok=False)
    assert stopped.returncode and "not done" in stopped.stderr
    hooked.git("push", "-q", "origin", "main:topic")
    hooked.write("specs/search/README.md", "Status: implemented\n")
    hooked.commit("docs: x\n\nSpec: search\nSpec-State: search in progress -> implemented")
    hooked.git("push", "-q", "origin", "main")


def test_a_commit_of_one_path_is_judged_by_what_it_records(hooked: Sandbox) -> None:
    """Rule: `git commit <path>` uses an index of its own, which only its environment names."""
    hooked.write("app.py", "x = 1\n")
    (hooked.root / "specs/search/README.md").write_text("Status: implemented\n")
    text = "docs: x\n\nSpec: search"
    refused = hooked.git("commit", "-m", text, "specs/search/README.md", ok=False)
    assert "in progress -> implemented" in refused.stderr
    hooked.git("commit", "-q", "-m", text, "app.py")


def test_a_worktree_is_held_to_the_same_rule(hooked: Sandbox) -> None:
    """Rule: hooks are shared by every worktree, and each is judged by its own index."""
    tree = hooked.root.parent / "tree"
    hooked.git("worktree", "add", "-q", "-b", "topic", str(tree))
    (tree / "app.py").write_text("x = 1\n")
    hooked.git("-C", str(tree), "add", "app.py")
    bad = hooked.git("-C", str(tree), "commit", "-m", "feat: x", ok=False)
    assert "add `Spec: <id>`" in bad.stderr
    hooked.git("-C", str(tree), "commit", "-q", "-m", "feat: x\n\nSpec: search")


def test_a_merge_with_a_conflict_can_be_finished(hooked: Sandbox) -> None:
    """Rule: finishing a merge runs the hook, and its message names no spec."""
    hooked.git("switch", "-q", "-c", "topic")
    hooked.write("notes.md", "theirs")
    hooked.commit("docs: theirs\n\nSpec: search")
    hooked.git("switch", "-q", "main")
    hooked.write("notes.md", "ours")
    hooked.commit("docs: ours\n\nSpec: search")
    assert hooked.git("merge", "topic", ok=False).returncode
    hooked.write("notes.md", "both")
    hooked.git("commit", "-q", "--no-edit")


def test_a_hook_that_exists_is_never_replaced(box: Sandbox) -> None:
    """Rule: somebody's pre-push is their gate; ours joins it by hand and then is recognised."""
    hook = box.root / ".git/hooks/pre-push"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nmake check\n")
    assert commits.install(box.repo) == {"commit-msg": "written", "pre-push": "kept"}
    assert hook.read_text() == "#!/bin/sh\nmake check\n"
    hook.write_text(f"#!/bin/sh\n{commits.JOIN['pre-push']}\nmake check\n")
    assert commits.install(box.repo) == {"commit-msg": "present", "pre-push": "present"}


def test_the_lines_to_join_a_hook_leave_it_its_input(hooked: Sandbox) -> None:
    """Rule: git gives the refs once; the gate that was there must still be able to read them."""
    seen = hooked.root.parent / "seen"
    hook = hooked.root / ".git/hooks/pre-push"
    hook.write_text(f"#!/bin/sh\n{commits.JOIN['pre-push']}\nprintf '%s' \"$refs\" > '{seen}'\n")
    remote = hooked.root.parent / "remote.git"
    hooked.git("init", "-q", "--bare", str(remote))
    hooked.git("push", "-q", str(remote), "main")
    assert "refs/heads/main" in seen.read_text()
    seen.unlink()
    hooked.git("commit", "-q", "--allow-empty", "--no-verify", "-m", "no spec")
    assert hooked.git("push", str(remote), "main", ok=False).returncode
    assert not seen.exists()
