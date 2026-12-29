# Webhook signature and delivery

Further reading (not a step), through any `books` server: book `web-back-end`, section `17.2.3` (receiving webhooks: signatures, replay, idempotency, retries).

Header: `x-signature: ts=<milliseconds>,v1=<hex>`. Manifest:

```
id:<data.id from the query string, lower-cased>;request-id:<x-request-id header>;ts:<ts>;
```

1. Split the header on `,` and each part on the first `=`.
2. Build the manifest. Omit the `id:` or `request-id:` pair if its value is missing; keep the
   trailing `;`.
3. HMAC-SHA256 in hex, key = the application's secret signature (panel, *Webhooks*), message =
   the manifest.
4. Compare in constant time with `v1`; reject with 401.
5. Optional on the page: compare `ts` with the time of receipt, within a tolerance.

The text says `ts` is in milliseconds, but the Bricks page's example (`ts=1704908010`) has ten digits,
the length of seconds, while the Orders page's has thirteen. [ours] Put the string in the manifest
unchanged, and check the unit before judging its age.

The panel's secret appears after saving the webhook configuration and does not expire; resetting it
is optional but recommended. Separate test and production URLs
are recommended.

The body is not part of the manifest. [ours] So a valid signature does not vouch for the body: fetch
the resource before acting.

| Topic | Fetch |
|---|---|
| `payment` | `/v1/payments/{id}` |
| `subscription_authorized_payment` | `/authorized_payments/{id}` |
| `topic_merchant_order_wh` | `/merchant_orders/{id}` |
| `topic_chargebacks_wh` | `/v1/chargebacks/{id}` |
| `topic_claims_integration_wh` | `/post-purchase/v1/claims/{id}` |

Subscriptions: the Peru page lists their topics in the panel. Text carried for Argentina, Brazil,
Chile and Uruguay says the panel is not available for them: check your country's page.

## Sources (read on 2026-12-03)

- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/additional-content/your-integrations/notifications/webhooks>
- <https://www.mercadopago.com.pe/developers/es/docs/checkout-pro-orders/resources/notifications/webhooks>
- <https://www.mercadopago.cl/developers/es/docs/checkout-pro-orders/notifications>
