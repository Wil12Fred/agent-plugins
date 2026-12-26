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

Lines marked **[ours]** are engineering advice, not Transbank's statement.

Oneclick exists only in mall form: a **parent** code holds the card inscription and one
or more **store** codes collect. The parent authenticates every call; each charge detail
names a store.

## Lifecycle

```
start(username, email, response_url) -> token, url_webpay
browser sends TBK_TOKEN=<token> to url_webpay           POST (one sentence also allows GET)
user types card, bank authenticates, or abandons, or times out
Transbank returns the browser to response_url
finish(token) within 60 s                              -> response_code, tbk_user
authorize(username, tbk_user, parent buy_order, details[])   any time later
status(parent buy_order) | refund(parent, store, child, amount) | delete(tbk_user, username)
```

## Traps

1. **`finish` has 60 seconds.** Past that, Transbank removes the inscription and the
   user. [ours] Call it from the return handler, before rendering anything.
2. **A return is not an approval.** Approved, rejected and timed-out returns all carry only
   `TBK_TOKEN`; only `finish` distinguishes them. An abandon adds `TBK_ORDEN_COMPRA` and
   `TBK_ID_SESION`. [ours] Branch on the parameters, then on `response_code`.
3. **Accept both GET and POST** at `response_url`. The method depends on the API version, and
   for an abandon also on the environment.
4. **One card per `username`.** Transbank recommends not letting a user with a card inscribe
   another until the first is deleted. If it happens, finishing the new inscription
   invalidates the previous `tbk_user`.
5. **`authorize` answers per detail.** Each needs `response_code == 0` **and**
   `status == "AUTHORIZED"`. One store can be approved and another rejected in the same
   call, so HTTP 200 proves nothing.
6. **`-96` to `-99` are not card declines.** `-96` means the `tbk_user` does not exist;
   `-97`, `-98`, `-99` are Oneclick limits (daily amount, amount per payment, daily count),
   defined at affiliation; the daily count is described per user.
7. **[ours] On any timeout of `authorize`, ask `status`** with the parent buy order before
   charging again.
8. **`delete` returns 204 with no body.** [ours] Do not parse it as JSON. `finish` needs an
   **empty** request body or it answers 422; the page's sample shows `{}`.
9. **Buy orders are at most 26 characters, parent and child,** and should be unique and different.

## Refund: one call, two operations

`refund` becomes a **reversal** if it is for the total and within 3 hours of confirmation;
afterwards it is always an **annulment**, by web service up to 90 days from the sale. `type` in the answer
says which (`REVERSED`, `NULLIFIED`). A reversed answer carries only `type`. Debit and
prepaid admit total and partial annulment; credit in merchant instalments admits only the
total. In a mall it acts on one store's transaction.

## Testing

Use the integration host and Transbank's public codes and cards, listed in
[`references/integration-environment.md`](references/integration-environment.md). [ours] Never use production codes as validation evidence. [ours] To force a decline, use a card
documented as rejected; the integration limits behind `-97` to `-99` are not published.

Validation requires a production commerce code and is checked against Transbank's own records.
[ours] Keep the buy orders and date-time of each test. Only after approval does Transbank send
the production secret.

## References

- [`references/api.md`](references/api.md) — endpoints, limits, codes, return cases, refunds.
- [`references/integration-environment.md`](references/integration-environment.md) — hosts,
  codes, test cards, validation process.

## Further reading

Book `payments-engineering`, sections `4.1` (undoing a payment before it settles: void and reversal against refund) and `9.1.2` (customer-initiated and merchant-initiated transactions on a stored card), through any `books` server. Not needed to follow this skill.
