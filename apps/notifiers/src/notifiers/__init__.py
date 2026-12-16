"""Where a short message to a person goes. Every product that tells somebody something chooses a
place here, by the same settings under its own prefix."""

from notifiers.choose import KINDS, chosen, settings
from notifiers.places import Command, DryRun, KdeConnect, Notifier, Silent

__all__ = [
    "KINDS",
    "Command",
    "DryRun",
    "KdeConnect",
    "Notifier",
    "Silent",
    "chosen",
    "settings",
]
