# mercadopago-sandbox

Test tooling for Mercado Pago: the published test cards and outcomes, notification signatures
(verify one, or make one for your own receiver), and lookup and refund of test payments. It
needs nothing else from this repository but `opscore`.

Written from the public documentation alone. **Run against the service on 2026-12-03** with a
`TEST-` token (site `pe`): payments approved and rejected, partial and final refund, the same
idempotency key twice (one refund), and the refunds list. The documented `GET …/refunds` answers
405, so the list is read from the payment. **Not run:** a real notification (`webhook` was checked
only against itself), `ts` from the service, other sites.

## Command

```bash
mercadopago-sandbox cards --site pe          # ar br cl co mx pe uy
mercadopago-sandbox outcomes                 # the cardholder name decides the result
mercadopago-sandbox payment show ID          # no payer, no card
mercadopago-sandbox payment refunds ID
mercadopago-sandbox payment refund ID [--amount 1.50] [--idempotency-key K]
mercadopago-sandbox webhook verify --signature H --data-id ID --request-id R [--max-age 300]
mercadopago-sandbox webhook sign --data-id ID --request-id R
mercadopago-sandbox config show | example
```

`--json` and `--quiet` go before the subcommand. **A refund is refused** (exit 5) without
`--confirm-prod-write`; `--dry-run` prints the exact request and sends nothing.

- **Only a `TEST-` access token is used.** `APP_USR` is refused: some products' *test* tokens
  carry it (M4), and so do production ones, so it proves nothing. Those products refund through
  the Orders API, which this does not cover.
- A refund first reads the payment and refuses unless `live_mode` is exactly `false`.
- Only a GET is repeated. A refund that gets no answer exits 8 and names its idempotency key:
  repeat it **with that key**.
- Amounts are exact decimals.
- `webhook verify` exits 3 on a bad signature. The signature does not cover the body: read the
  resource before acting. `--max-age` is off by default; the page calls `ts` milliseconds and its
  example has seconds, so both are read, by size.

## Library

```python
from mercadopago_sandbox import verify

verify(secret, header, data_id="1", request_id="r", max_age=300).valid
```

## Configuration

Option → environment → `$XDG_CONFIG_HOME/mercadopago-sandbox/config.toml` (or the file in
`MERCADOPAGO_SANDBOX_CONFIG`) → default. Every variable is `MERCADOPAGO_SANDBOX_` + the key in
capitals.

| Key | Default | |
|---|---|---|
| `base_url` | the API host | it or this machine; nothing else |
| `access_token` | refused when unset | secret, `TEST-` only |
| `webhook_secret` | refused when unset | secret |
| `site` | refused when unset | country of the test cards |
| `timeout` | `30` | seconds per call |
| `retries` | `2` | times a read is repeated (0 to 5) |

## Sources (read on 2026-12-03)

- M1 cards and outcomes: `/developers/en/docs/checkout-bricks/integration-test/test-cards` on
  mercadopago `.com.ar`, `.com.br`, `.cl`, `.com.co`, `.com.mx`, `.com.pe`, `.com.uy`, such as
  <https://www.mercadopago.com.pe/developers/en/docs/checkout-bricks/integration-test/test-cards>
  (the outcomes are those of `.com.pe`)
- M2 signature: <https://www.mercadopago.com.pe/developers/en/docs/checkout-pro-orders/resources/notifications/webhooks>
  (*Without SDKs*)
- M3 payment, refunds (and the `TEST-` tokens of their samples):
  <https://www.mercadopago.com.pe/developers/en/reference/online-payments/checkout-api-payments/get-payment/get>,
  <https://www.mercadopago.com.pe/developers/en/reference/online-payments/checkout-api-payments/create-refund/post>,
  <https://www.mercadopago.com.pe/developers/en/reference/online-payments/checkout-api-payments/get-refunds/get>
- M4 credentials: <https://www.mercadopago.com.pe/developers/en/docs/your-integrations/credentials>

## Left out

- **Paying.** A payment needs a card token made by the vendor's form in a browser, whose
  structure is not documented. Future, if ever.
- **`APP_USR` test tokens and the Orders API**: see above.
- **Serving a webhook receiver.** `webhook sign` and any HTTP client test yours.

## Prove it first

1. In *Your integrations*, copy a test access token. If it does not start with `TEST-`, stop:
   this tool is not for that product.
2. Make a test payment from your own page with a card of `cards --site` and the name `APRO`; another
   with `FUND`. `payment show` both: approved and rejected, `live_mode` false.
3. `payment refund ID --amount 1` dry, then with `--confirm-prod-write`; repeat it with the same
   `--idempotency-key`: one refund in `payment refunds`.
4. Configure a test webhook URL, *simulate* a notification from the panel (test payments send none),
   and `webhook verify` what arrived, with the header, the request id and the query's `data.id`.
   Change one character: exit 3. Note whether `ts` has 10 or 13 digits.
5. `webhook sign` a request and send it to your receiver: accepted. Reset the secret: refused.
