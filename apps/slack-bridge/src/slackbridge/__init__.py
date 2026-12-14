"""Slack as a conversation channel of the session manager, and the ``slack-bridge`` command.

``config``    Slack's own credentials and settings
``api``       the Slack Web API calls made here
``access``    what a Slack message is (kind, plain, whose thread) and who may press a button
``inbound``   a Slack event as a :class:`agent_sessions.ports.Message`
``files``     attachments, fetched only from Slack
``channel``   the plugin (``agent_sessions.channels``: ``slack``)
``apps``      the contract of the package that draws the app, and how it is found
``surface``   what that package is given: the sessions, who may drive them, and Slack
``bolt_app``  the Socket Mode connection
``mcp_server`` the tools a worker answers with
``testing``   the fake Slack of this package's tests and of the apps' own
``cli`` …     ``slack-bridge`` (``slackbridge``, the old name, for one release)

The policy (who may drive what, routes, queue, ledger, sessions) is the session manager's.
"""
