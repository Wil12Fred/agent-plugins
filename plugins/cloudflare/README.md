# cloudflare

3 skills about Cloudflare, written from public documentation only. Each `SKILL.md` holds the
decisions and traps; `references/` holds the facts, every page ending in its sources and the day
they were read.

| Skill | Answers |
|---|---|
| `cloudflare-pages-deploys` | direct upload with wrangler, production branch against preview, preview URLs, variables per environment, rollbacks |
| `cloudflare-edge` | proxied against DNS-only records, CNAME flattening, Authenticated Origin Pulls, WAF custom and rate limiting rules, Tunnel and SSH through Access |
| `cloudflare-logs-and-analytics` | GraphQL Analytics datasets, filters and per-dataset limits, sampling, Log Explorer and Logpush |

The read side has a companion CLI, [`cloudprobe`](../../apps/cloudprobe):
`cloudprobe cloudflare requests` lists edge requests for a host and path, and
`cloudprobe cloudflare sql` runs read-only SQL against the Log Explorer. It writes nothing.

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). A vendor changes its pages without notice: a
reference is a dated reading, not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
