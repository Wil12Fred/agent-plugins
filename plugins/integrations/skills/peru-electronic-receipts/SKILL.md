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

This is about one field, the buyer's document, which is where integrations lose sales.

## The decision

| Receipt | Buyer document |
|---|---|
| Factura | RUC (`6`). Exceptions exist for export-type operations, and one for receipts that support a person's deductible expenses, which admits RUC or DNI |
| Boleta, total above S/ 700 or the buyer asks | type and number required |
| Boleta, otherwise | may go without one |

"Above" and "at" differ between texts: the receipt rule says the amount *exceeds* S/ 700, while the
sales register asks for detail when it is *equal or greater*. Treat exactly 700 as
requiring it.

## Rules that survive

1. **Validate by type.** DNI is exactly 8 digits. RUC is exactly 11 digits with a modulo 11
   check digit. A foreigner's card and a passport are **alphanumeric, variable, up to 12**. Do
   not tighten them to what today's documents look like, because older ones stop matching.
2. **Absent is not unknown.** A missing type may take your default. A type you do not
   recognise must be refused, since coercing it to DNI puts a wrong document on a fiscal receipt
   that is valid in form.
3. **Keep the number a string.** Leading zeros are significant.
4. **Letters are codes.** `A` to `F` sit beside digits, so an integer column or enum loses them.
5. **An intermediary may use its own codes.** Map explicitly from catalogue 06 to the provider's
   table and test every pair. Provider limits are narrower than SUNAT's: find out which one
   rejects before telling anyone "SUNAT does not allow it".
6. **A document you can format-check is not a document you verified.** Format rules say nothing
   about the holder's name.

## Before changing the path

Count the document types and number shapes already accepted in production. If every stored DNI
is 8 digits and every RUC 11, the strict rule breaks nothing; if not, you have found the
rows to handle first. Codes, lengths and sources:
[`references/document-types.md`](references/document-types.md).
