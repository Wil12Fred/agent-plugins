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

Find out **which charge type created the charge** before anything else. The same
refund call has three different payers.

| Charge type | Refund and dispute debit | Original Stripe fee | Platform's share comes back by |
|---|---|---|---|
| Direct | the connected account | platform or connected account, by its fee configuration | `refund_application_fee=true`; the default keeps it |
| Destination | **the platform** | the platform | `reverse_transfer=true`; the default leaves the money with the connected account |
| Separate charge + transfer | **the platform** | the platform | a transfer reversal you create yourself; the refund never touches the transfer |

Three facts decide most arguments:

1. **Stripe does not return its processing fee on a refund.** A full refund always
   leaves someone short by at least that fee. "Nobody loses" is not an option;
   choosing who loses is a business decision, so name it and ask.
2. **A refund debits the available balance, not the pending one.** When it does not
   cover, a card refund waits as `pending` and fails after 45 days
   (`insufficient_funds`); other payment methods fail at once. Do not record a refund
   as done on creation.
3. **A transfer reversal needs the connected account's available balance** to exceed
   the amount, unless connected reserves are enabled. After a payout it can fail, so
   a reversal is a step that fails in normal operation.

## Work out the result before writing code

Write the net of every party, in minor units, for one concrete sale: customer,
connected account, platform, Stripe. If the four do not sum to zero, a fee is missing.
Do it twice: full refund and partial refund.

For a separate charge and transfer of `P`, with Stripe fee `S` and transfer `T`:

| | Sale | Refund `P`, reverse `T` | Refund `P`, reverse nothing |
|---|---|---|---|
| Customer | −P | 0 net | 0 net |
| Connected account | +T | 0 net | +T net |
| Platform | P − S − T | −S net | −S − T net |

Reversing **more than `T`** cannot be done on that sale's transfer, because a reversal
is capped at what is left unreversed. Code that still collects more is
taking it from another sale's transfer.

## Reviewing a Connect refund

- The reversal targets **the transfer of the refunded charge** (stored id, or
  `source_transaction`), never "the newest transfers of this account".
- A partially refunded charge is handled: the total refunded cannot exceed the charge.
  Checking only `charge.refunded === true` misses it.
- **Two operations, so a half-done state exists.** Decide which half is acceptable.
  Refund first leaves the platform exposed; reverse first leaves the connected account
  debited for a customer who was not paid. Persist each id before the next call, use an
  idempotency key per step, and give an operator a way to finish or undo.
- Asynchronous methods: do not transfer until `charge.succeeded`. A failed payment does
  not undo a separate transfer.
- `refund.failed` is handled. A failed refund puts the money back in the balance and
  the customer must be paid another way.

## Webhooks in one paragraph

Verify `Stripe-Signature` over the **raw** body, answer 2xx before doing work, store
processed event ids, and assume no order: `created` has one-second resolution and must
not order or deduplicate. A connected account's direct charges arrive at an endpoint
listening to *connected accounts*; destination and separate charges belong to the
platform account. Detail: [`references/webhooks.md`](references/webhooks.md).

## References

- [`references/charge-types-and-refunds.md`](references/charge-types-and-refunds.md) —
  the rule and its source for each charge type, fees, disputes and partial captures.
- [`references/webhooks.md`](references/webhooks.md) — signature, retries, replays,
  duplicates.
