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

Lines marked **[ours]** are engineering advice, not Mercado Pago's statement. The Peru site files Bricks
under "Integración vía Payments API (legacy)": [ours] check the Orders API before a new build.

The Brick tokenises the card in the browser and gives your page form data. **Your
server creates the payment.**

## Browser side

- Load `https://sdk.mercadopago.com/js/v2`, build with the **public** key, create the
  Brick on a container whose id must match the one passed to `create`.
- **Destroy it when leaving the view** (`cardPaymentBrickController.unmount()`) and create
  a new one on return. [ours] Look here first when a single-page app renders it twice.
- `onSubmit` returns a promise: resolve it when your server answers and reject it on
  failure. [ours] Make sure it always settles.
- [ours] Handle `onError`; logging it and continuing hides configuration errors.
- With the JS SDK the device id is already collected. Adding the security script by hand
  is only for pages without it; then send it as `X-meli-session-id`.

## Server side

- Minimum body: `token`, `transaction_amount`, `installments`, `payment_method_id`,
  `payer.email`.
- **`X-Idempotency-Key` is mandatory.** The page suggests a UUID v4. [ours] Use one
  key per *attempt to buy* and reuse it on retry; a new one per HTTP call cannot mark a retry.
- The page asks to compare what the Brick sent with the purchase you stored. [ours] Take the
  amount from your session.
- The outcome is in `status`. [ours] Do not read a 2xx as approval.

## Webhooks

[ours] The notification is a hint; the truth is a `GET` of the resource afterwards.

- Answer 200 or 201 within **22 seconds**; otherwise it is retried every 15 minutes, and
  after the third attempt at longer intervals, without stopping. [ours] Be idempotent.
- A `notification_url` on the payment **overrides** the one configured in the panel.
- **Test payments: the vendor's pages conflict.** The Payments API page, in its section on a
  per-payment URL, says payments made with test credentials notify nothing and only the panel
  configuration can be used to test; its panel section says the test URL is tested with test
  credentials. The Orders page shows test notifications. [ours] Test with the panel's test URL
  and simulation, and do not read a silent sandbox as a broken endpoint.
- Validate `x-signature` with the official SDK, or by the recipe in
  [`references/webhooks.md`](references/webhooks.md). Check three
  details: `data.id` comes from the **query string**, upper case is **lower-cased**, and an
  absent value is **removed** from the manifest rather than left empty.

## Sandbox

The outcome is chosen by the **cardholder name** (`APRO`, `FUND`, …), not by the card. `APRO`
approves, `CONT` stays pending, the rest fail (`TEST` is for amount rules). Cards, names and accounts: [`references/sandbox.md`](references/sandbox.md). Validate with the
application's test credentials; a test *account* is for scenarios that need a second signed-in
party, and buyer and seller must be from the same country.

## Document types

`GET /v1/identification_types` lists the types. [ours] Use it instead of a list of spellings,
normalise accents and punctuation before comparing, and never default an unknown type to the local
id card.

Lifecycle and payment-creation facts with their sources: [`references/bricks.md`](references/bricks.md).

## Further reading

Book `payments-engineering`, sections `7.2.1` (hosted fields and payment pages: the card tokenised in the browser) and `11.1.1` (idempotency keys), through any `books` server. Not needed to follow this skill.
