---
name: mercadopago-bricks
description: >
  Use when integrating, testing or debugging Mercado Pago Checkout Bricks or its
  webhooks — a Brick that does not render or renders twice, a payment created twice, a
  sandbox result that is not the expected one, choosing between test credentials and
  test accounts, a notification that never arrives or fails x-signature validation.
  Gives the Brick lifecycle, the server-side contract, the sandbox rules and the exact
  signature recipe. Do not use for Checkout Pro preference design, Point terminals or
  subscriptions beyond their notification topics, or for how one project stores its
  credentials.
---

# Mercado Pago Bricks

The Brick tokenises the card in the browser and gives your page form data. **Your
server creates the payment.** Most defects are on the line between the two.

## Browser side

- Load `https://sdk.mercadopago.com/js/v2`, build with the **public** key, create the
  Brick on a container whose id matches the one passed to `create`. A mismatch renders
  nothing.
- **Destroy it when leaving the view** (`cardPaymentBrickController.unmount()`) and create
  a new one on return. In a single-page app, omitting this leaves the old instance alive.
- `onSubmit` returns a promise: resolve it when your server answers and reject it on
  failure. A promise that never settles is a form stuck in its loading state.
- Handle `onError`; logging it and continuing hides configuration errors.
- With the JS SDK the device id is already collected. Adding the security script by hand
  is only for pages without it; then send it as `X-meli-session-id`.

## Server side

- Minimum body: `token`, `transaction_amount`, `installments`, `payment_method_id`,
  `payer.email`.
- **`X-Idempotency-Key` is mandatory.** One key per *attempt to buy*, reused on retry. A new
  UUID per HTTP call protects nothing.
- **The amount comes from your session, not from the browser.** Compare what the Brick sent
  with the purchase you stored.
- The payment is what `status` says. A 2xx on creation includes rejected and pending.

## Webhooks

The notification is a hint; the truth is a `GET` of the resource afterwards.

- Answer 200 or 201 within **22 seconds**; otherwise it is retried every 15 minutes, and
  after the third attempt at longer intervals, without stopping. Be idempotent.
- A `notification_url` on the payment **overrides** the one configured in the panel. Look
  there first when notifications go to the wrong place.
- **Payments made with test credentials send no notifications.** Only the panel's simulation
  tests the receiver, so a silent sandbox is not a broken endpoint.
- Validate `x-signature` with the official SDK, or by the recipe in
  [`references/webhooks.md`](references/webhooks.md). Three details cause most false
  rejections: `data.id` comes from the **query string**, it must be **lower-cased**, and an
  absent value is **removed** from the manifest rather than left empty.

## Sandbox

The outcome is chosen by the **cardholder name** (`APRO`, `FUND`, …), not by the card. Cards,
names and account rules: [`references/sandbox.md`](references/sandbox.md). Prefer the
application's test credentials; a test *account* is for scenarios that need a second signed-in
party, and buyer and seller must be from the same country.

## Document types

Do not map document labels by a list of spellings you have seen. Ask the API for the country's
identification types, normalise accents and punctuation before comparing, and **refuse an
unknown type** instead of defaulting it to the local id card: a default turns a foreign
document into a wrong but valid-looking invoice.

Lifecycle and payment-creation facts with their sources: [`references/bricks.md`](references/bricks.md).
