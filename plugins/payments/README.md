# payments

3 skills about payment gateways, written from public documentation only. Each `SKILL.md`
holds the decisions and traps; `references/` holds the facts, every page ending in its
sources and the day they were read.

| Skill | Answers |
|---|---|
| `stripe-connect-money-flow` | who is debited by a refund, a dispute or a fee, per Connect charge type; webhook delivery |
| `transbank-oneclick-mall` | inscription and charge lifecycle, return cases, refund windows, the public integration environment |
| `mercadopago-bricks` | Bricks lifecycle, sandbox cards and outcome names, test accounts, webhook signature |

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). A vendor changes its pages without notice: a
reference is a dated reading, not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
