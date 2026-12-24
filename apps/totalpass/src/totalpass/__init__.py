"""TotalPass's public partner API, from its public documentation (see README)."""

from totalpass.client import Client
from totalpass.summary import summarise
from totalpass.webhooks import read

__all__ = ["Client", "read", "summarise"]
