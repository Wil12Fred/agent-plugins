"""Slack as a conversation channel of the gateway, and the ``slackbridge`` command.

``config``    Slack's own credentials and settings
``api``       the Slack Web API calls made here
``access``    what a Slack message is (kind, plain, whose thread) and who may press a button
``inbound``   a Slack event as a :class:`gateway.ports.Message`
``files``     attachments, fetched only from Slack
``channel``   the plugin (``gateway.channels``: ``slack``)
``blocks``    Block Kit rendering; ``ui`` streamed progress of a button's instruction
``bolt_app``  the Socket Mode app; ``listeners`` buttons, slash commands, modals, home
``mcp_server`` the tools a worker answers with
``cli`` …     ``slackbridge``

The policy (who may drive what, routes, queue, ledger, sessions) is the gateway's.
"""
