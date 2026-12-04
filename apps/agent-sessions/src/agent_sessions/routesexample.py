"""The commented routes template ``agent-sessions routes example`` prints."""

from __future__ import annotations

from collections.abc import Mapping

from agent_sessions.ports import WorkerRuntime
from agent_sessions.routes import ROUTE_KEYS

EXAMPLE = '''\
# Alert routes — `agent-sessions config show` says where this file is read from.
#
# Each [[route]] watches some channels and hands every alert, and every reply in a tracked
# alert's thread, to one named session, the worker, that a worker runtime starts and owns.
# Nothing is ever written to these channels. Validate with:  agent-sessions routes check
#
# When this file exists the old single-route variables are ignored (one warning says so).

# Optional: a channel may build links to messages with it.
workspace_url = "https://chat.example.com"

# A worker is declared once, as a profile: which runtime starts it (`engine`), where (`cwd`),
# with which of that runtime's keys, and how many live sessions of it may exist (`instances`;
# 1 for now). Its session is named after the profile. Routes name the profile; a channel
# belongs to exactly one route.

[profile.support-worker]
# engine = "<runtime>"                # which worker runtime; default: the only one installed
cwd = "/path/to/project"              # required, absolute; where the worker runs
instances = 1                         # one live session, named "support-worker"
# ...and any key of that runtime (listed at the end)

[[route]]
name = "critical"                     # required, unique
channels = ["C0000000001"]            # required; a channel belongs to one route
trigger = "TICKET CRITICO"            # phrase making a top-level message an alert;
                                      # accent-, case- and emoji-insensitive
# channel_triggers = { C0000000001 = "*" }  # optional per-channel override of `trigger`
# test_channels = ["C0000000009"]     # optional; same handling, the prompt says "test"
ignore_users = ["U0000000001"]        # optional; never routed (the operator's own posts)
worker_profile = "support-worker"     # the worker its alerts are handed to
# via = "<channel plugin>"            # optional; whose channels these are; default: any
# follow_thread_days = 5              # optional: stop following a thread after this
# backfill_hours = 24                 # optional: catch-up window on start; 0 = off
# seed_state = "/path/to/state.json"  # optional; read-only {"alerts": {message: {...}}} seed
instructions = """
Triage the alert following your instructions for this kind of alert.
"""

[[route]]
name = "questions"
channels = ["C0000000002"]
trigger = "*"                         # every top-level human message is a question
ignore_users = ["U0000000001"]
worker_profile = "support-worker"
instructions = "Answer the question following your instructions for questions."

[[route]]
name = "owner"
channels = ["C0000000003"]            # the control channel: once a route claims it, no
                                      # message there opens a new session any more
trigger = "*"
from = ["U0000000001"]                # only these authors open items, and their thread
                                      # replies are routed; must not overlap ignore_users.
                                      # Posts made through an API are not theirs.
worker_profile = "support-worker"
instructions = "Do what the operator asks, following your instructions for requests."

# A route may instead declare its worker itself, without a profile (the form before profiles):
#   session = "support-worker"  cwd = "/path/to/project"  worker = "<runtime>"  + runtime keys
'''


def example(runtimes: Mapping[str, WorkerRuntime]) -> str:
    """The template, naming the extra keys each installed runtime understands."""
    lines = [
        f"# Keys of the {key!r} worker runtime: {', '.join(sorted(r.keys() - ROUTE_KEYS))}\n"
        for key, r in sorted(runtimes.items())
        if r.keys() - ROUTE_KEYS
    ]
    return EXAMPLE + ("\n" + "".join(lines) if lines else "")
