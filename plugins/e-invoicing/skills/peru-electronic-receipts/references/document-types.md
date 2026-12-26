# Document types and formats

Further reading (not a step), through any `books` server: book `erp-foundations`, section `13.3.3` (the buyer's identity document: catalogue No. 06).

| Code | Document | Register length | Characters | Fixed? |
|---|---|---|---|---|
| `0` | non-resident without RUC / other | 15 | alphanumeric | variable |
| `1` | DNI | 8 | digits | fixed |
| `4` | foreigner's card (carné de extranjería) | 12 | alphanumeric | variable |
| `6` | RUC | 11 | digits, modulo 11 | fixed |
| `7` | passport | 12 | alphanumeric | variable |
| `A` | diplomatic id | 15 | digits | fixed |
| `B` | residence-country id, non-resident | 15 | alphanumeric | variable |
| `C` | TIN, natural person | 15 | alphanumeric | variable |
| `D` | IN, legal person | 15 | alphanumeric | variable |
| `E` | Andean migration card (TAM) | 15 | alphanumeric | variable |
| `F` | temporary stay permit (PTP) | 15 | alphanumeric | variable |
| `G` | safe-conduct (salvoconducto) | not in the 2021 register table | | |

Codes: SUNAT catalogue 06 (annex 8) as amended by the annexes of resolution 123-2022, which lists `0`
to `G`. The 2017 copy stopped at `D`. **The current catalogue could not be opened (the portal answered
403), so later codes are unverified: check it; do not hard-code this list as closed.**

The lengths and characters are the sales register's (RVIE, 2021). In the receipt schema (annex 9-A,
UBL 2.1, factura, in 123-2022) the buyer's number is `an..15` and the type is `an1` from catalogue 06,
with no length per type in that row. The receipt validator's spreadsheet was not readable.

## Modulo 11 for RUC

The register annex only says the RUC takes modulo 11. **[ours]** Use a tested library or SUNAT's own
lookup rather than a formula from memory.

## Not verified

Article 17.2(a) of resolution 097-2012 and 19.2(a) of 117-2017 (factura exceptions) were not opened.

## Sources (read on 2026-12-03)

- Catalogue 06 (annex II), factura buyer document (field 11), UBL field 17: <https://www.sunat.gob.pe/legislacion/superin/2022/anexo-123-2022.pdf>
- Electronic boleta, when type and number are required (field 11): <https://www.sunat.gob.pe/legislacion/superin/2019/anexoII-114-2019.pdf>
- Register type and number rules, and the S/ 700 "equal or greater" rule: <https://www.sunat.gob.pe/legislacion/superin/2021/anexo-112-2021.pdf>
- Older catalogue 06: <https://www.sunat.gob.pe/legislacion/superin/2017/anexoE-245-2017.pdf>
