---
name: stripe-connect-money-flow
description: >
  Use when a platform on Stripe Connect has to decide or explain who pays — refunding
  a direct, destination or separate charge, reversing a transfer, returning an
  application fee, absorbing the Stripe fee, covering a dispute — or when reviewing
  code that refunds through Connect or consumes Stripe webhooks. Gives the rule per
  charge type, the order of operations and the failure that each order leaves behind.
  Do not use for a single-account Stripe integration with no connected accounts, for
  choosing prices or products, or for how one particular project wired its accounts —
  that is the project's own documentation.
---

# Stripe Connect: who pays when money goes back

Lines marked **[ours]** are engineering advice, not Stripe's statement.

Find out **which charge type created the charge** before anything else. The same
refund call has three different payers.

| Charge type | Refund and dispute debit | Original Stripe fee | Platform recovers the transfer by | Connected account recovers the application fee by |
|---|---|---|---|---|
| Direct | the connected account | platform or connected account, by its fee configuration | no transfer involved | `refund_application_fee=true`; default: the platform keeps it |
| Destination | **the platform** | the platform | `reverse_transfer=true`; default: the connected account keeps the money | `refund_application_fee=true`, which also requires reversing the transfer; default: the platform keeps it |
| Separate charge + transfer | **the platform** | the platform | a transfer reversal you create; the refund never touches the transfer | the fee is what you did not transfer |

On a partial refund, `reverse_transfer` and `refund_application_fee` act in proportion.

Three facts decide most arguments:

1. **Stripe does not return the original processing fee on a refund**, so someone is
   normally short by it. The same page conflicts with itself for refunds processed as a
   *reversal*, saying no fees are withheld there: verify on the balance transaction.
   [ours] Who loses is a business decision; ask.
2. **A refund debits the available balance, not the pending one.** When it does not
   cover, a card refund waits as `pending` and fails after 45 days
   (`insufficient_funds`); refunds of other payment methods fail. **Exception:** when a
   destination-charge refund also attempts a transfer reversal and the connected account
   is short, the request errors and no refund is created. [ours] Do not record a refund
   as done on creation.
3. **A transfer reversal needs the connected account's available balance** to exceed
   the amount, unless connected reserves are enabled. [ours] Expect it to fail
   after a payout.

## Work out the result before writing code [ours]

Write the net of customer, connected account, platform and Stripe, in minor units, for a full
and a partial refund. If the four do not sum to zero, a fee is missing.

For a separate charge and transfer of `P`, with Stripe fee `S` and transfer `T`, if the fee is kept:

| | Sale | Refund `P`, reverse `T` | Refund `P`, reverse nothing |
|---|---|---|---|
| Customer | −P | 0 net | 0 net |
| Connected account | +T | 0 net | +T net |
| Platform | P − S − T | −S net | −S − T net |

Reversing **more than `T`** cannot be done on that sale's transfer, because a reversal
is capped at what is left unreversed. Code that collects more takes
it from another sale.

## Reviewing a Connect refund [ours, except where Stripe is named]

- The reversal targets **the transfer of the refunded charge** (stored id, or
  `source_transaction`), never "the newest transfers of this account".
- A partially refunded charge is handled: the total refunded cannot exceed the charge.
  Stripe: `charge.refunded` is still false on a partial refund.
- **Two operations, so a half-done state exists.** Refund first exposes the
  platform; reverse first debits the connected account for a customer not yet paid. Persist each id before the next call, use an
  idempotency key per step, and give an operator a way to finish or undo.
- Stripe: with asynchronous methods and separate transfers, wait for `charge.succeeded`;
  with `source_transaction`, a failed payment leaves the platform funding the transfer until
  reversed. On *destination* charges Stripe reverses it automatically.
- `refund.failed` is handled. Stripe: the money returns to the balance and the customer
  must be paid another way.

## Webhooks in one paragraph

Verify `Stripe-Signature` over the **raw** body, answer 2xx before doing work, store
processed event ids, and assume no order: `created` has one-second resolution and must
not order or deduplicate. A connected account's direct charges arrive at an endpoint
listening to *connected accounts*; destination and separate charges are created on the
platform, so [ours] expect them on the own-account scope and verify in a sandbox. Detail: [`references/webhooks.md`](references/webhooks.md).

## References

- [`references/charge-types-and-refunds.md`](references/charge-types-and-refunds.md) —
  the rule and its source for each charge type, fees, disputes and partial captures.
- [`references/webhooks.md`](references/webhooks.md) — signature, retries, replays,
  duplicates.

## Further reading

Book `payments-engineering`, sections `10.2` (money flows on a platform: three ways to charge, and netting who bears refunds, chargebacks and fees) and `6.2.2` (fees on refunds and chargebacks), through any `books` server. Not needed to follow this skill.
