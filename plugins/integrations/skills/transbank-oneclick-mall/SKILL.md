---
name: transbank-oneclick-mall
description: >
  Use when integrating, testing, certifying or debugging Transbank Webpay Oneclick
  Mall in Chile — card inscription (start, TBK_TOKEN, finish), charging a stored
  tbk_user, per-store details, reversal versus annulment windows, the public
  integration environment with its test cards, or Transbank's validation before
  production. Gives the state machine, the traps and the exact public test data. Do
  not use for Webpay Plus one-off payments beyond the shared refund and test-card
  rules, for other gateways, or for how one project stores its commerce codes.
---

# Transbank Oneclick Mall

Oneclick exists only in mall form: a **parent** code holds the card inscription and one
or more **store** codes collect. The parent authenticates every call; each charge detail
names a store.

## Lifecycle

```
start(username, email, response_url) -> token, url_webpay
browser POSTs TBK_TOKEN=<token> to url_webpay          (a form post, not a link)
user types card, bank authenticates, or abandons, or times out
Transbank returns the browser to response_url
finish(token) within 60 s                              -> response_code, tbk_user
authorize(username, tbk_user, parent buy_order, details[])   any time later
status(parent buy_order) | refund(parent, store, child, amount) | delete(tbk_user, username)
```

## Traps

1. **`finish` has 60 seconds.** Past that, Transbank removes the inscription and the
   user. Call it from the return handler, synchronously, before rendering anything.
2. **A return is not an approval.** Approved, rejected and timed-out returns all carry only
   `TBK_TOKEN`; only `finish` distinguishes them. An abandon adds `TBK_ORDEN_COMPRA` and
   `TBK_ID_SESION`. Branch on the parameters, then on `response_code`.
3. **Accept both GET and POST** at `response_url`. The method depends on the API version, and
   for an abandon also on the environment.
4. **One card per `username`.** A new completed inscription invalidates the previous
   `tbk_user`. Overwriting a stored one is correct; keeping both is not.
5. **`authorize` answers per detail.** Each needs `response_code == 0` **and**
   `status == "AUTHORIZED"`. One store can be approved and another rejected in the same
   call, so HTTP 200 proves nothing.
6. **`-96` to `-99` are not card declines.** `-96` means the `tbk_user` does not exist;
   `-97`, `-98`, `-99` are the merchant's own Oneclick limits (daily amount, amount per
   payment, daily count), set at affiliation: another card hits the same limit.
7. **On any timeout of `authorize`, ask `status`** with the parent buy order before
   charging again.
8. **`delete` returns 204 with no body.** A JSON parser here reports a failure that did not
   happen. `finish`, in turn, needs an **empty** request body or it answers 422.
9. **Buy orders are at most 26 characters, parent and child,** and should be unique and different.

## Refund: one call, two operations

`refund` becomes a **reversal** if it is for the total and within 3 hours of confirmation;
afterwards it is always an **annulment**, up to 90 days from the sale. `type` in the answer
says which (`REVERSED`, `NULLIFIED`). A reversed answer carries only `type`. Debit and
prepaid admit total and partial annulment; credit in merchant instalments admits only the
total. In a mall it acts on one store's transaction.

## Testing

Use the integration host and Transbank's public codes and cards, listed in
[`references/integration-environment.md`](references/integration-environment.md). Any other
card is meaningless there, and production codes must never be used for validation evidence.
To force a decline use a rejected card for the inscription; a charge above the configured
maximum produces a limit code, which is a different failure.

Validation before production is per **mall** code, checked against Transbank's own records,
so keep the parent buy order and the date-time of each test. Only after it is approved does
Transbank send the production secret.

## References

- [`references/api.md`](references/api.md) — endpoints, limits, codes, return cases, refunds.
- [`references/integration-environment.md`](references/integration-environment.md) — hosts,
  codes, test cards, validation process.
