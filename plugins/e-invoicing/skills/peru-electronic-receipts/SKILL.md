---
name: peru-electronic-receipts
description: >
  Use when code in Peru decides which identity document goes on a boleta or factura —
  mapping a buyer's document to SUNAT's catalogue 06, accepting a foreigner's card or a
  passport, deciding when a boleta must identify the buyer, or validating a RUC or DNI
  before sending. Gives the codes, the format rules and where each is published. Do
  not use for tax rates, accounting advice, transport or withholding documents, for a
  particular invoicing provider's API, or for e-invoicing in another country.
---

# Peruvian electronic receipts: the buyer's document

This is about one field, the buyer's document. Lines marked **[ours]** are engineering advice, not
SUNAT's statement.

## The decision

| Receipt | Buyer document |
|---|---|
| Factura | RUC (`6`). Exceptions: the operations in 17.2(a) of resolution 097-2012 or 19.2(a) of 117-2017, which carry a hyphen (those articles were not opened: unverified); and operation type `0112` (deductible expenses of a natural person), which admits RUC or DNI |
| Boleta, total above S/ 700, or the buyer asks | type and number required |
| Boleta for goods sold in the Tacna Commercial Zone, total above US$ 25 or equivalent | type and number required |
| Boleta supporting the transport of goods, alone or with a guía de remisión | type and number required |
| Boleta the buyer wants in order to deduct certain services from fourth and fifth category income | DNI or RUC |
| Boleta, none of the above | type and number not required |

The receipt annex says the amount *exceeds* S/ 700, while the sales register asks for detail when it
is *equal or greater*. [ours] Treat exactly 700 as requiring it.

## Rules that survive

1. **Two length rules, do not mix them.** The factura's UBL field is alphanumeric up to 15, one
   rule for all types (the boleta's was not checked). The sales register (RVIE) is narrower: DNI exactly 8 digits, RUC exactly 11 with modulo 11,
   foreigner's card and passport alphanumeric up to 12. [ours] Validate DNI and RUC by type, and do
   not tighten the others to what today's documents look like.
2. **[ours] Absent is not unknown.** A missing type may take your default. Never coerce an unfamiliar
   type to DNI: that puts a wrong document on a fiscal receipt that is valid in form.
3. **[ours] The list of codes is open.** The published catalogue has gained codes. Check the current
   catalogue; do not hard-code the list as closed, and send an unfamiliar code to review.
4. **[ours] Keep the number a string.** Leading zeros are significant.
5. **[ours] Codes include letters.** An integer column or enum loses them.
6. **[ours] An intermediary may use its own codes and limits.** Map explicitly from catalogue 06,
   test every pair, and find out which side rejects before blaming SUNAT.
7. **[ours] A document you can format-check is not a document you verified.**

## Before changing the path [ours]

Count the document types and number shapes already accepted in production. If every stored DNI
is 8 digits and every RUC 11, the strict rule breaks nothing; if not, you have found the
rows to handle first. Codes, lengths and sources:
[`references/document-types.md`](references/document-types.md).

## Further reading

Book `erp-foundations`, section `13.3` (electronic payment receipts in Peru: kinds of *comprobantes de pago*, electronic issuance and sending to SUNAT, catalogue No. 06), written from the SUNAT resolutions themselves, through any `books` server. Not needed to follow this skill.
