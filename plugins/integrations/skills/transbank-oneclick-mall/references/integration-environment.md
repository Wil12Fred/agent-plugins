# Integration environment and validation

Everything here is public test data from Transbank's developer site. It only works on
`https://webpay3gint.transbank.cl`.

## Cards

| Card | Number | CVV | Expiry | Result |
|---|---|---|---|---|
| Visa | `4051 8856 0044 6623` | 123 | any | approved |
| American Express | `3700 0000 0002 032` | 1234 | any | approved |
| Mastercard | `5186 0595 5959 0568` | 123 | any | rejected |
| Redcompra (debit) | `4051 8842 3993 7763` | none | none | approved |
| Redcompra (debit) | `4511 3466 6003 7060` | none | none | approved |
| Redcompra (debit) | `5186 0085 4123 3829` | none | none | rejected |
| Prepaid Visa | `4051 8860 0005 6590` | 123 | any | approved |
| Prepaid Mastercard | `5186 1741 1062 9480` | 123 | any | rejected |

Bank authentication form: RUT `11.111.111-1`, password `123`.

Debit takes neither expiry nor CVV, so an automated test must not wait for those fields on it.

## Commerce codes

| Product | Parent | Stores |
|---|---|---|
| Oneclick Mall | `597055555541` | `597055555542`, `597055555543` |
| Oneclick Mall, deferred capture | `597055555547` | `597055555548`, `597055555549` |
| Webpay Plus | `597055555532` | — |
| Webpay Plus Mall | `597055555535` | `597055555536`, `597055555537` |

One shared integration secret serves all the Webpay codes. It is printed on the source page and
preconfigured in the SDKs; do not copy it into a repository, where a scanner cannot tell it
from a real one.

## Validation

1. Test in integration with the code whose configuration matches the contracted product
   (immediate or deferred capture).
2. Have a production commerce code already: Transbank validates only merchants that own one.
   The secret comes by email after approval.
3. Oneclick Mall, Webpay Plus and Webpay Plus Mall go through the validation form linked from
   the source page; other products by sending evidence by email. The form has moved before,
   so follow the link rather than a bookmarked URL.
4. Have the shop logo ready: GIF or PNG, 130×59.
5. Transbank compares the test cases with its own records and either confirms or lists what to fix.
6. In production, switch host, code and secret, then make one real 50-peso purchase; at least one
   real transaction is required to close it.

## Sources (read on 2026-12-03)

- <https://www.transbankdevelopers.cl/documentacion/como_empezar>
