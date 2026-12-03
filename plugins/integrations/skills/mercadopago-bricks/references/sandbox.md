# Sandbox cards, outcomes and accounts

## Cards (Peru site; cards differ by country)

| Card | Number | CVV | Expiry |
|---|---|---|---|
| Mastercard credit | `5031 7557 3453 0604` | 123 | 11/30 |
| Visa credit | `4009 1753 3280 6176` | 123 | 11/30 |
| American Express | `3711 803032 57522` | 1234 | 11/30 |
| Mastercard debit | `5178 7816 2220 2455` | 123 | 11/30 |

Read the page for your country again before a test run: the set has changed over time.

## Outcome by cardholder name

| Name | Result | Name | Result |
|---|---|---|---|
| `APRO` | approved | `CARD` | missing card number |
| `OTHE` | rejected, general | `INST` | invalid instalments |
| `CONT` | pending | `DUPL` | duplicate payment |
| `CALL` | needs authorisation call | `LOCK` | card disabled |
| `FUND` | insufficient funds | `CTNA` | card type not allowed |
| `SECU` | bad security code | `ATTE` | PIN attempts exceeded |
| `EXPI` | expiry problem | `BLAC` | blacklisted |
| `FORM` | form error | `UNSU` | not supported |

`APRO` and `OTHE` are documented with document number `123456789`. Any card can be combined with
any name. `TEST` exercises amount rules.

## Test accounts

- Not needed to validate an integration: use test credentials first.
- One is created with the application; 15 at most. Types: seller, buyer, integrator.
- The country is fixed at creation, and buyer and seller must share it.
- Signing in may ask for a six-digit code; it is shown with the account's data in the panel.
- They cannot open the panel's admin sections, such as credentials.

## Sources (read on 2026-12-03)

- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/additional-content/your-integrations/test/cards>
- <https://www.mercadopago.com.pe/developers/es/docs/checkout-bricks/additional-content/your-integrations/test/accounts>
