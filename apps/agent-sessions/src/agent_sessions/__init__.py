"""Routes, queue, ledger and dispatch between channels, engines and workers.

The session manager names none of the three. It finds each one by entry point
(:mod:`agent_sessions.registry`) behind the ports in :mod:`agent_sessions.ports`, and it
starts, lists and explains itself with none installed. :func:`agent_sessions.core.build` is the
one composition root.
"""
