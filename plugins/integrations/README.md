# integrations

Six skills about services a project uses and does not control. Each `SKILL.md`
holds the decisions and traps; `references/` holds the facts, every page ending in
its sources and the day they were read.

`[ours]` marks engineering advice; what is not marked is the vendor's published
statement. Where a vendor's pages disagree, the skill says so and what to verify.

| Skill | Answers |
|---|---|
| `stripe-connect-money-flow` | who is debited by a refund, a dispute or a fee, per Connect charge type; webhook delivery |
| `transbank-oneclick-mall` | inscription and charge lifecycle, return cases, refund windows, the public integration environment |
| `mercadopago-bricks` | Bricks lifecycle, sandbox cards and outcome names, test accounts, webhook signature |
| `peru-electronic-receipts` | which identity document a boleta or factura can carry, and how to validate it |
| `meta-pixel-events` | standard events, the `Purchase` contract, consent, deduplication, safe verification |
| `totalpass-partner-api` | authentication, occurrences, visibility, slot confirmation and check-in |

## What may be written here

Only what a vendor publishes without a login, **rewritten**, with its URL and the
date. Not what a partner portal says, not an OpenAPI file, not behaviour known only
from one company's incidents. A provider whose documentation asks for a password or
an approved partner account has no skill here, on purpose.

A vendor changes its pages without notice: a reference is a dated reading, not a
guarantee. Re-read the source before acting on a fact that moves money.

There is no code: the facts that could be code (signature checks, API clients)
are already in each vendor's SDK.
