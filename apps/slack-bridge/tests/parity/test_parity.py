"""The new code does what the old code did, proved by running both.

The reference commit is exported and installed in an environment of its own; the current tree
in another. Each runs the same corpus (:mod:`corpus`) of Slack events, commands, buttons,
deliveries, start-ups and command lines, over the same fake Slack, fake programs and fake clock
(:mod:`driver`). Every Slack call, every program run, every answer and every file is compared,
and a difference must be covered by a rule of :mod:`allow` that gives its reason.

Integration: it builds environments, and needs the repository's history.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import allow  # noqa: E402
import corpus  # noqa: E402
import runner  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def raw(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Any], dict[str, Any]]:
    work = tmp_path_factory.mktemp("parity")
    old = runner.build(work / "old", runner.export(work / "src"), runner.OLD_PACKAGES)
    new = runner.build(work / "new", runner.ROOT, runner.NEW_PACKAGES)
    return (
        runner.run("old", old, corpus.SCENARIOS, work / "run-old"),
        runner.run("new", new, corpus.SCENARIOS, work / "run-new"),
    )


@pytest.fixture(scope="module")
def sides(raw: tuple[dict[str, Any], dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """What is compared: the new side with the command read by its old name (allow.RENAMED)."""
    before, after = raw
    return before, allow.renamed(after)


Sides = tuple[dict[str, Any], dict[str, Any]]


def test_every_scenario_ran_on_both_sides(sides: Sides) -> None:
    """Control: a scenario that broke the driver would agree with itself about nothing."""
    for side in sides:
        assert set(side) == set(corpus.SCENARIOS)
        broken = {n: s for n, s in side.items() if "died" in s}
        stopped = {
            n for n, s in side.items() if any(e[0] == "scenario" for e in s.get("errors", []))
        }
        assert not broken and not stopped


def test_the_corpus_makes_the_reference_do_things(sides: Sides) -> None:
    """Control: an empty trace on both sides is equal, and proves nothing."""
    before, _ = sides
    calls = [c for s in before.values() for c in s["slack"]]
    ran = [p for s in before.values() for p in s["programs"]]
    methods = {c[0] for c in calls}
    assert len(calls) > 400 and len(ran) > 150
    assert methods >= {
        "chat.postMessage",
        "chat.update",
        "chat.delete",
        "chat.postEphemeral",
        "conversations.history",
        "conversations.replies",
        "views.open",
        "views.publish",
    }
    silent = [
        n
        for n, s in before.items()
        if not any(s[k] for k in ("slack", "answers", "programs", "cli"))
    ]
    assert set(silent) == {
        "deliver_drain_fails",  # in silence: that is the difference
        "deliver_drain_unrouted",
        "start_no_routes",
        "start_catch_up_off",
    }


def test_the_rename_is_needed_and_only_renames(raw: Sides) -> None:
    """Control for :func:`allow.renamed`: the new side does tell a worker the new name, so the
    normalisation is not one nothing needs; and it touches the command, not paths or names."""
    _, after = raw
    assert "slack-bridge items set" in json.dumps(after)
    assert allow.renamed(after) != after
    sample = {"x": ["run `slack-bridge worker restart`", "/opt/slack-bridge x", "a_slack-bridge b"]}
    assert allow.renamed(sample) == {
        "x": ["run `slackbridge worker restart`", "/opt/slack-bridge x", "a_slack-bridge b"]
    }


def test_nothing_differs_without_a_reason(sides: Sides) -> None:
    found = runner.differences(*sides)
    unexplained = [d for d in found if not any(r.covers(d) for r in allow.RULES)]
    assert not unexplained, "\n\n".join(map(str, unexplained[:20]))


def test_every_allowed_difference_still_happens(sides: Sides) -> None:
    """Rule: a rule nothing needs hides the next difference that happens to look like it."""
    found = runner.differences(*sides)
    unused = [r.name for r in allow.RULES if not any(r.covers(d) for d in found)]
    assert not unused
    assert all(len(r.reason) > 20 for r in allow.RULES)


def test_the_comparison_can_fail(sides: Sides) -> None:
    """Control: one changed word, one lost call and one extra key are all seen."""
    before, _ = sides
    name = "reply_listing"
    for spoil in (
        lambda s: s["slack"][-1][2].__setitem__("text", "otra cosa"),
        lambda s: s["programs"].pop(),
        lambda s: s["files"][0].__setitem__("extra", {}),
    ):
        import copy

        changed = {name: copy.deepcopy(before[name])}
        spoil(changed[name])
        found = runner.differences({name: before[name]}, changed)
        assert found and not any(r.covers(d) for d in found for r in allow.RULES)
