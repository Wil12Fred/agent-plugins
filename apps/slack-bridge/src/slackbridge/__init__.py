"""The gateway between Slack and local agent sessions.

Drives the sessions of every installed engine from a private Slack channel: list them, read
their last answer, send an instruction, and run the Socket Mode listener that does all of
that automatically when a message arrives.

Layout:

``config``   env/secret resolution (bot vs user token, allowlist, control channel)
``api``      the Slack Web API calls the bridge makes
``access``   the allowlist and the "never answer yourself" guards
``engines``  the engine port and its plugins (``claude-sessions``, ``codex-sessions``)
``sessions`` the one dispatch policy every entry point shares
``replies``  turning a Slack thread into an instruction for a session
``blocks``   Block Kit rendering
``ui``       streamed progress + final answer
``watchdog`` background health alerts
``listeners``/``bolt_app``  the Socket Mode app
``cli``      ``slackbridge``
"""
