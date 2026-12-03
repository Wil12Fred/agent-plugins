# Webhook signature and delivery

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

The panel's secret appears after saving the webhook configuration and does not expire; resetting it
is optional but recommended. Test and production have separate URLs.

The body is not part of the manifest. A valid signature says that Mercado Pago sent *a* notification for
that id, so fetch the resource before acting.

| Topic | Fetch |
|---|---|
| `payment` | `/v1/payments/{id}` |
| `subscription_authorized_payment` | `/authorized_payments/{id}` |
| `topic_merchant_order_wh` | `/merchant_orders/{id}` |
| `topic_chargebacks_wh` | `/v1/chargebacks/{id}` |
| `topic_claims_integration_wh` | `/post-purchase/v1/claims/{id}` |

Panel configuration is not available for subscription integrations; those set the URL when
creating the payment.

## Sources (read on 2026-12-03)

- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/additional-content/your-integrations/notifications/webhooks>
- <https://www.mercadopago.com.pe/developers/es/docs/your-integrations/notifications/webhooks>
- <https://www.mercadopago.cl/developers/es/docs/checkout-pro-orders/notifications>
