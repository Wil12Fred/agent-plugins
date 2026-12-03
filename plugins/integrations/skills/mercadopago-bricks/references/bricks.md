# Brick lifecycle and payment creation

- Shared start: script or `@mercadopago/sdk-react`, then `new MercadoPago(PUBLIC_KEY)` and
  `.bricks()`.
- Card Payment Brick: `create('cardPayment', containerId, settings)`, with
  `initialization.amount` and callbacks `onReady`, `onSubmit`, `onError`. Leaving the screen
  requires `unmount()`.
- The fields sent by `onSubmit` are documented in the SDK repository, linked from the
  integration page.
- Payment creation: `POST /v1/payments` from the server with the private key. Mandatory
  `token`, `transaction_amount`, `installments`, `payment_method_id`, `payer.email`, plus the
  `X-Idempotency-Key` header. The documentation suggests comparing browser data with your own
  stored session. `status` carries the outcome.
- The Peru site lists Bricks under "Integración vía Payments API (legacy)".
- Device id: collected by the JS SDK; otherwise `MP_DEVICE_SESSION_ID` from the security script,
  sent in `X-meli-session-id`. Native apps have their own device SDK.

## Sources (read on 2026-12-03)

- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/common-initialization>
- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/card-payment-brick/default-rendering>
- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/card-payment-brick/payment-submission>
- <https://github.com/mercadopago/sdk-js/blob/main/docs/bricks/card-payment.md>
- <https://www.mercadopago.com.pe/developers/es/reference/online-payments/checkout-api-payments/identification-types/get>
- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/how-tos/improve-payment-approval/recommendations>
