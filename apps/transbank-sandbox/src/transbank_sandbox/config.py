"""What ``transbank-sandbox`` can be configured with.

No commerce code or key is built in, not even the ones Transbank publishes for everybody: they
are read from here, so that a scanner never has to tell a public key from a real one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from opscore import config, rest
from opscore.config import Config, Product, Setting

INTEGRATION = "webpay3gint.transbank.cl"
PRODUCTION = "webpay3g.transbank.cl"


def base_url(value: Any) -> str:
    """Integration, or this machine. This product has no production mode to switch on."""
    if urlsplit(config.text(value).strip()).hostname == PRODUCTION:
        raise ValueError("is production: this tool only drives the integration environment")
    return rest.endpoint(value, [INTEGRATION])


def code(value: Any) -> str:
    found = config.text(value).strip()
    if not (found.isascii() and found.isdigit() and len(found) == 12):
        raise ValueError("expected a commerce code of 12 digits")
    return found


PRODUCT = Product(
    "transbank-sandbox",
    (
        Setting(
            "base_url",
            base_url,
            f"https://{INTEGRATION}",
            "The integration host. Production is refused.",
            "TRANSBANK_SANDBOX_BASE_URL",
        ),
        Setting(
            "oneclick_code",
            code,
            None,
            "Oneclick Mall parent commerce code for integration.",
            "TRANSBANK_SANDBOX_ONECLICK_CODE",
        ),
        Setting(
            "webpay_code",
            code,
            None,
            "Webpay Plus commerce code for integration.",
            "TRANSBANK_SANDBOX_WEBPAY_CODE",
        ),
        Setting(
            "api_secret",
            rest.secret,
            None,
            "The integration Api Key Secret (published in Transbank's 'Cómo empezar').",
            "TRANSBANK_SANDBOX_API_SECRET",
            secret=True,
        ),
        Setting(
            "tbk_user",
            rest.secret,
            None,
            "The inscription to charge or delete, as `inscription finish --reveal` gave it.",
            "TRANSBANK_SANDBOX_TBK_USER",
            secret=True,
        ),
        Setting(
            "timeout", rest.seconds, 30.0, "Seconds a call may take.", "TRANSBANK_SANDBOX_TIMEOUT"
        ),
        Setting(
            "retries",
            rest.retries,
            2,
            "Times a status query is repeated; anything else never.",
            "TRANSBANK_SANDBOX_RETRIES",
        ),
    ),
)


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    return PRODUCT.load(options=options, environ=environ)
