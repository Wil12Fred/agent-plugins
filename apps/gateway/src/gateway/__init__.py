"""Routes, queue, ledger and dispatch between channels, engines and workers.

The gateway names none of the three. It finds each one by entry point (:mod:`gateway.registry`)
behind the ports in :mod:`gateway.ports`, and it starts, lists and explains itself with none
installed. :func:`gateway.core.build` is the one composition root.
"""
