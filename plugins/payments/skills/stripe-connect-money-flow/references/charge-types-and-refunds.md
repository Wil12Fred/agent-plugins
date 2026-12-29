# Charge types, refunds, fees and disputes

Further reading (not a step), through any `books` server: book `payments-engineering`, sections `10.2.1` (three ways to charge) and `10.2.2` (netting: who bears refunds, chargebacks and fees).

## Direct charges

- The refund is created as the connected account and debits it. With an insufficient
  balance a card refund stays `pending`; it is processed automatically when funds
  arrive, and fails after 45 days. [D1] [D4]
- The application fee is **not** refunded unless asked. `refund_application_fee=true`
  returns all of it on a full refund and a proportional part on a partial one. It can
  also be refunded separately. [D1]
- Capturing less than authorised does not shrink `application_fee_amount`: the whole fee
  is collected and can push the connected account negative. [D1]
- A dispute debits the connected account; if it cannot, responsibility depends on who answers
  for its negative balance. The dispute fee follows its fee configuration. Stripe does not return the application fee whatever the outcome. [D4] [D5]
- Application fee objects are created asynchronously by default; listen for
  `application_fee.created` rather than expecting one in the charge response. [D1]

## Destination charges

- The platform pays the Stripe fee. With `application_fee_amount`, the full amount goes
  to the destination and the fee comes back; with `transfer_data[amount]`, only that
  amount is transferred and no application-fee object exists to report on. [D2]
- The refund debits the platform and, **by default, the destination keeps what it was
  given**. `reverse_transfer=true` pulls it back. [D2]
- Capturing less than authorised limits the application fee to what was captured; a fee that
  large leaves nothing for the connected account. Direct charges have no such limit. [D1] [D2]
- By default the platform keeps the application fee on a refund. `refund_application_fee=true`
  gives it back and requires reversing the transfer too; both are proportional on a partial
  refund. [D2]
- A refund that also attempts a reversal errors when the connected account is short, instead of
  staying `pending`. [D4]
- A failed or cancelled refund returns to the platform; paying the connected account again takes
  a new transfer. If an asynchronous payment fails, Stripe reverses the transfer. [D2]
- Refund and dispute amounts, with or without `on_behalf_of`, come from the platform. [D4] [D5]

## Separate charges and transfers

- The platform is debited for the Stripe fee, refunds and chargebacks. Stripe recommends
  this type only where the platform is responsible for connected accounts' negative
  balances. [D3]
- Refunding has no effect on the transfers. Recover by a smaller later transfer or by
  reversing. [D3]
- Reversal: whole or partial, several times up to the transfer amount; meant for refunds
  or disputes of the related charge or to correct a transfer. It fails on a transfer
  already fully reversed, or for more than is left. [D3] [D6]
- It needs the connected account's available balance to be greater than the amount, or
  connected reserves. Blocking refunds on the account does not block reversals. [D3]
- `source_transaction` ties a transfer to a charge: the request succeeds before the
  funds settle, the money moves when they do, and it cannot be added later. Several
  transfers may share one while their sum fits the charge. Without it, a transfer above
  the available balance fails, and automatic payouts can empty that balance first. [D3]
- With an asynchronous payment method, avoid `source_transaction` and wait for
  `charge.succeeded`: if the payment fails the platform has already funded the transfer. [D3]
- `transfer_group` associates objects; the page gives it no effect on amounts or timing. [D3]

## Refunds, all types

- Full or partial, as many as fit; the sum cannot exceed the charge. [D7]
- Only to the original payment method. [D7]
- The processing fee of the original payment is not returned. A refund made shortly
  after the payment may appear as a *reversal*: the charge drops off the statement and no
  ARN is available (other references may be). The page defines a reversal as having no fees
  withheld, which conflicts with its general sentence: verify on the balance transaction. [D7]
- Card refunds reach the customer in about 5–10 business days; a failure can come back up
  to 30 days later. [D7]
- An uncaptured PaymentIntent is cancelled, not refunded. [D7]
- Bank-debit methods risk a double credit if a refund and a bank dispute cross. [D7]
- Recommended minimum event: `refund.created`; `refund.updated` and `refund.failed` also exist.
  `charge.refund.updated` is deprecated. [D7]
- In a sandbox, pending refunds do not expire. [D7]

## Disputes and reversing for them

If the dispute is accepted, the transfer can be reversed at once. If it is contested, wait for the outcome:
sending the money back after a win is a new transfer with its own surprises. Where Stripe
is responsible for the account's negative balance, a reversal can fail for lack of funds
and has to be retried. [D5]

## Not stated in these pages

Country-specific refund fees, and how long a connected account's balance stays available
under a given payout schedule. Check the pricing page of the country.

## Sources (read on 2026-12-03)

- [D1] <https://docs.stripe.com/connect/direct-charges>
- [D2] <https://docs.stripe.com/connect/destination-charges>
- [D3] <https://docs.stripe.com/connect/separate-charges-and-transfers>
- [D4] <https://docs.stripe.com/connect/charges>
- [D5] <https://docs.stripe.com/connect/disputes>
- [D6] <https://docs.stripe.com/api/transfer_reversals/create>
- [D7] <https://docs.stripe.com/refunds>
- [D8] <https://docs.stripe.com/api/charges/object> (`refunded`, `amount_refunded`)
