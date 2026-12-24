"""What ``mercadopago-sandbox`` can be configured with.

The API has one host, so the environment is decided by the access token alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from opscore import config, rest
from opscore.config import Config, Product, Setting

HOST = "api.mercadopago.com"
TEST_PREFIX = "TEST-"


def base_url(value: Any) -> str:
    return rest.endpoint(value, [HOST])


def test_token(value: Any) -> str:
    """Only a ``TEST-`` token.

    ``APP_USR`` is refused although some products' test tokens carry it: production ones do
    too, so nothing in it says which one it is.
    """
    found = rest.secret(value)
    if not found.startswith(TEST_PREFIX) or len(found) == len(TEST_PREFIX):
        raise ValueError("expected a TEST- access token")
    return found


PRODUCT = Product(
    "mercadopago-sandbox",
    (
        Setting(
            "base_url",
            base_url,
            f"https://{HOST}",
            "The API host.",
            "MERCADOPAGO_SANDBOX_BASE_URL",
        ),
        Setting(
            "access_token",
            test_token,
            None,
            "A test access token: it starts with TEST-. Any other is refused, APP_USR included.",
            "MERCADOPAGO_SANDBOX_ACCESS_TOKEN",
            secret=True,
        ),
        Setting(
            "webhook_secret",
            rest.secret,
            None,
            "The application's secret signature (Your integrations, Webhooks).",
            "MERCADOPAGO_SANDBOX_WEBHOOK_SECRET",
            secret=True,
        ),
        Setting(
            "site", config.text, None, "Country of the test cards.", "MERCADOPAGO_SANDBOX_SITE"
        ),
        Setting(
            "timeout", rest.seconds, 30.0, "Seconds a call may take.", "MERCADOPAGO_SANDBOX_TIMEOUT"
        ),
        Setting(
            "retries",
            rest.retries,
            2,
            "Times a read is repeated; a refund never.",
            "MERCADOPAGO_SANDBOX_RETRIES",
        ),
    ),
)


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    return PRODUCT.load(options=options, environ=environ)
