"""The parity rules that can be judged without building either side: offline, so ``make check``
runs them."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import allow  # noqa: E402


def test_the_command_is_read_back_by_its_old_name_wherever_it_starts() -> None:
    """Rule: ``slack-bridge`` followed by its arguments is the command, also at the start of a
    string or of a line. Applied to JSON text, the one after a newline followed an escaped
    ``\\n`` and was left as it was, so a hand-over listing commands one per line would have
    read as a difference."""
    side = {
        "s": {
            "programs": [
                ["tmux", "send-keys", "--", "Al empezar:\nslack-bridge items set C:1 --status x"],
                "slack-bridge check",
            ],
            "slack": [{"text": "run `slack-bridge worker restart`.\n\tslack-bridge health"}],
        }
    }
    assert allow.renamed(side) == {
        "s": {
            "programs": [
                ["tmux", "send-keys", "--", "Al empezar:\nslackbridge items set C:1 --status x"],
                "slackbridge check",
            ],
            "slack": [{"text": "run `slackbridge worker restart`.\n\tslackbridge health"}],
        }
    }


def test_what_is_not_the_command_is_left_as_it_is() -> None:
    """Control: a path, a unit or plugin name, and the name with no arguments are not the
    command, and the rest of the structure (keys, numbers, nesting) comes back unchanged."""
    side = {
        "s": {
            "cli": [
                [["service-unit"], 0, {"unit": "/opt/slack-bridge serve", "n": 3, "ok": True}],
                "plugin_slack-bridge_x y",
                "apps/slack-bridge tests",
                "the slack-bridge.",
                None,
            ]
        }
    }
    assert allow.renamed(side) == side
