# Document types and formats

| Code | Document | Length | Characters | Fixed? |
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

The codes are SUNAT's identity-document catalogue (catalogue 06 of annex 8 of resolution
097-2012). The copy read here, from 2017, shows `0` to `D`; `E` and `F` come from the
sales-register table. **The lengths and character rules come from the electronic sales register
annex (RVIE, 2021), not from the receipt schema.** They are the published format rule for the
same codes, and the receipt validator's own spreadsheet could not be read (the portal answered
403). Check the current catalogue before adding a code: newer documents may exist.

## Modulo 11 for RUC

The register annex only says the RUC takes modulo 11. Use a tested library or SUNAT's own lookup
rather than a formula from memory.

## Sources (read on 2026-12-03)

- Catalogue 06: <https://www.sunat.gob.pe/legislacion/superin/2017/anexoE-245-2017.pdf>
- Type and number rules, and the S/ 700 "equal or greater" register rule: <https://www.sunat.gob.pe/legislacion/superin/2021/anexo-112-2021.pdf>
- Factura buyer document: <https://www.sunat.gob.pe/legislacion/superin/2022/anexo-123-2022.pdf>
- Boleta above S/ 700: <https://orientacion.sunat.gob.pe/03-boleta-de-venta>
- Boleta, on request or above S/ 700 (search excerpt of the annex only): <https://www.sunat.gob.pe/legislacion/superin/2019/anexoII-114-2019.pdf>
