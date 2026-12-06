# Oneclick Mall API facts

Hosts: `https://webpay3gint.transbank.cl` (integration), `https://webpay3g.transbank.cl`
(production). Base path `/rswebpaytransaction/api/oneclick/v1.2`. Headers
`Tbk-Api-Key-Id` (commerce code) and `Tbk-Api-Key-Secret`. Channel: TLS 1.2. [T2]

| Operation | Call | Limits worth knowing |
|---|---|---|
| start | `POST /inscriptions` | username 40, email 100, response_url 255; token is 64 |
| finish | `PUT /inscriptions/{token}` | empty body (the sample shows `{}`) |
| delete | `DELETE /inscriptions` | answers 204 |
| authorize | `POST /transactions` | buy_order 26 for parent and child; store code 12 |
| status | `GET /transactions/{buy_order}` | parent buy order |
| refund | `POST /transactions/{buy_order}/refunds` | store code, child buy order, amount; whole numbers in CLP |
| capture | `PUT /transactions/capture` | only for deferred-capture codes |

Detail statuses: `INITIALIZED`, `AUTHORIZED`, `REVERSED`, `FAILED`, `NULLIFIED`,
`PARTIALLY_NULLIFIED`, `CAPTURED`. [T2]

Payment types: `VD` debit, `VP` prepaid, `VN` normal, `VC` instalments, `SI` three without
interest, `S2` two without interest, `NC` N without interest. [T2]

HTTP: 401 bad key or secret, 404 transaction not found, 422 validation or business failure;
errors carry `error_message`. [T2]

Response codes: `0` approved; `-96` unknown `tbk_user`; `-97` daily amount, `-98` amount per
payment, `-99` daily number of payments. [T2] The limits are defined at affiliation; the daily count is
per user. [T1] Other rejections are listed in [T3].

## Inscription

The customer must already be signed in to the shop. The form allows 4 minutes (10 in
integration) and then aborts. A 50-peso transaction is made and not captured. [T1]

Return parameters [T1]:

| Case | Parameters | Method |
|---|---|---|
| Completed, approved or rejected | `TBK_TOKEN` | GET from API 1.1, POST before |
| Timeout | `TBK_TOKEN` | same |
| Abandon | `TBK_TOKEN`, `TBK_ORDEN_COMPRA`, `TBK_ID_SESION` | GET from API 1.1 and POST before (production); in integration GET only with API 1.1 exactly |

Deferred capture: one capture per authorisation, not above the authorised amount, no debit or
prepaid. [T1] Ordinary Webpay deferred capture allows seven calendar days. [T3]

## Reversal and annulment

Reversal: within 3 hours of confirmation, total amount, credit, debit or prepaid. After that
always an annulment; by web service within 90 days of the sale. Debit and prepaid: total or
partial, from API 1.2. Credit: total for normal, issuer instalments and merchant
instalments; partial only for normal and issuer instalments. If the sale was already paid out,
the amount is withheld from later payouts. [T3]

## Inconsistent in the source

The reference types `buy_order` as a number while allowing letters, and gives the capture
commerce code length 6 although codes have 12 digits. [ours] Treat both as strings. [T2]

T1 allows sending the token by POST or GET in one sentence and says POST in another; T2 says POST.
[ours] Use POST and test it.

## Sources (read on 2026-12-03)

- [T1] <https://www.transbankdevelopers.cl/documentacion/oneclick>
- [T2] <https://www.transbankdevelopers.cl/referencia/oneclick>
- [T3] <https://www.transbankdevelopers.cl/producto/webpay>
