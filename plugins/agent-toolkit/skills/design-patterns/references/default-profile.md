# Default design profile

```
profile: agent-toolkit/design-patterns default-profile
version: 1.0
```

The recommended default for a repository that has not declared its own. A
project profile **extends** this one and lists only its differences (see the
[template](#writing-a-project-profile) at the end); every rule it does not
mention applies as written here.

Each rule has an id (`M1`, `S3`, `A2`…) so a project profile and a review can
refer to it precisely, and a link to the [catalog](catalog.md) entry that
explains it.

- **MUST** — a violation is a finding in review, whatever the size of the change.
- **SHOULD** — the default; deviating needs a reason a reviewer can read
  (a comment, the commit message, or the project profile).
- **AVOID** — patterns that are usually over-engineering here; using one needs
  the "needed when" signal from its catalog entry to be visibly present.

Thresholds are **prompts to look, not reasons to cut**. A file over the soft
limit that is one flat table is fine; a 120-line file doing three jobs is not.

---

## MUST

| Id | Rule | Catalog |
|---|---|---|
| M1 | **No default host, account, project, cluster, credential, tenant or scope in code** — including test fixtures and default arguments. Read from configuration; when unset, raise an error that **names the variable** that fixes it. | [fail-fast-config](catalog.md#fail-fast-config) |
| M2 | Where "no scope" is a legitimate mode, configuration keeps **three states**: unset → refuse, `""` → everything, value → that value. | [fail-fast-config](catalog.md#fail-fast-config) |
| M3 | **Entry points are thin.** A CLI command, HTTP handler or job handler only parses input, calls one service function, and renders the result or the error. No business rule, no query, no loop over domain data. | [layering](catalog.md#layering) |
| M4 | **Dependencies point inward.** Entry points do not import repositories or adapters to call them directly; domain/service code does not import HTTP frameworks, drivers or CLI libraries. | [dip](catalog.md#dip) · [layering](catalog.md#layering) |
| M5 | **Inject the five non-deterministic dependencies at boundaries**: HTTP transport, database connection, clock, random source, filesystem root. No `datetime.now()` / `Date.now()` / `random()` / hard-coded paths inside logic that has tests. | [di-boundaries](catalog.md#di-boundaries) |
| M6 | **Destructive or shared-state writes are guarded**: dry-run is the default, applying needs an explicit confirm flag, and the result is read back and verified. | [command](catalog.md#command) |
| M7 | **Retries only on idempotent operations** (or ones carrying an idempotency key), with a bounded attempt count, capped exponential backoff with jitter, and only on transient errors. Every network call has a timeout. | [retry-idempotency](catalog.md#retry-idempotency) |
| M8 | **External input is parsed once, at the boundary**, into typed values, with an actionable error. No `except Exception: pass`; no catch that drops the cause (`raise ... from e` / `{ cause }`). | [boundary-errors](catalog.md#boundary-errors) |
| M9 | **Resources are released on every path**: `with` / `try…finally` / `using` for connections, files, locks, temp dirs, subprocesses. | [resource-lifetime](catalog.md#resource-lifetime) |
| M10 | **An override honours its contract**: no `NotImplementedError` overrides, no stronger preconditions, no new exception types callers do not expect. Second implementations share a contract test. | [lsp](catalog.md#lsp) |
| M11 | **Every rule-enforcing test names the rule** and includes a control case; a test offered as proof of a fix has been seen to fail with the fix reverted. | [test-names](catalog.md#test-names) · [mutation-proof](catalog.md#mutation-proof) |
| M12 | **Never mock what you do not own.** Wrap a third-party client in an adapter and fake the adapter. | [test-doubles](catalog.md#test-doubles) · [adapter](catalog.md#adapter) |

## SHOULD

| Id | Rule | Threshold | Catalog |
|---|---|---|---|
| S1 | Keep modules cohesive and under the soft limit. | **400 lines** per module soft limit; **800** hard (needs a reason) | [size-cohesion](catalog.md#size-cohesion) |
| S2 | Keep functions short and at one level of abstraction. | **50 lines** / **4 parameters** / nesting depth **3** — beyond, look for an extraction or a value object | [size-cohesion](catalog.md#size-cohesion) · [srp](catalog.md#srp) |
| S3 | Data crossing a layer is immutable: frozen dataclasses (`frozen=True, slots=True`), `tuple`/`Mapping`; `Readonly<>` / `readonly T[]` in TypeScript. | — | [value-object](catalog.md#value-object) |
| S4 | A primitive with rules (money, email, id, duration) becomes a value object validated at construction. | when the same validation appears **twice** | [value-object](catalog.md#value-object) |
| S5 | Expected outcomes are in the return type (`T \| None`, a union, a result); bugs and broken environments raise. Follow the codebase's existing idiom when it has one. | — | [result-vs-exceptions](catalog.md#result-vs-exceptions) |
| S6 | Separate deciding (pure) from doing (I/O) from presenting (formatting). | — | [srp](catalog.md#srp) |
| S7 | Persistence behind a repository whose methods use domain words and return domain values. | once a service has rules worth testing without the database | [repository](catalog.md#repository) |
| S8 | External APIs behind a port in the domain's vocabulary, with one adapter per technology; a facade for a multi-step sequence used in two or more places. | — | [ports-adapters](catalog.md#ports-adapters) · [facade](catalog.md#facade) |
| S9 | Declare narrow interfaces at the consumer, structurally (`typing.Protocol`, TS `interface` / `Pick<>`). | — | [isp](catalog.md#isp) · [interface-rule](catalog.md#interface-rule) |
| S10 | Wire concrete implementations in one composition root (the entry point / `main`), with a plain factory function where the choice depends on configuration. | — | [factory](catalog.md#factory) · [di-boundaries](catalog.md#di-boundaries) |
| S11 | Share behaviour by composition; inheritance only when a framework requires it or for a one-level "is-a". | hierarchy depth **≤ 2** (base + one) | [composition](catalog.md#composition) |
| S12 | Prefer fakes and stubs asserting on outcomes; spies/mocks only where the interaction *is* the behaviour. | — | [test-doubles](catalog.md#test-doubles) |
| S13 | Variants selected at run time are a table or a strategy, not a repeated `if/elif` chain. | from the **third** variant | [strategy](catalog.md#strategy) · [ocp](catalog.md#ocp) |

## AVOID

| Id | Avoid | Unless | Catalog |
|---|---|---|---|
| A1 | **An interface/Protocol with one implementation and no test double.** No `IFoo` beside `Foo` by habit. | a second implementation or a test double exists in this change | [interface-rule](catalog.md#interface-rule) |
| A2 | **Extracting a shared helper on the second copy.** | the third copy appears, or two copies have already diverged | [yagni-kiss-dry](catalog.md#yagni-kiss-dry) |
| A3 | **Parameters, hooks, config options or extension points no caller uses.** | this change adds the caller | [yagni-kiss-dry](catalog.md#yagni-kiss-dry) |
| A4 | **A `FooFactory` / `FooBuilder` class** where a function, a `classmethod`, keyword arguments or an options object would do. | construction is genuinely incremental or order-dependent | [factory](catalog.md#factory) · [builder](catalog.md#builder) |
| A5 | **In-process events / observer** for a single consumer, or for reactions that must succeed or fail with the change. | several independent consumers, order irrelevant | [observer](catalog.md#observer) |
| A6 | **A DI container or service locator.** Constructor/parameter injection and one composition root. | dozens of services with lifetimes the framework already manages | [di-boundaries](catalog.md#di-boundaries) |
| A7 | **Retry loops in more than one layer** for the same call (they multiply). | — | [retry-idempotency](catalog.md#retry-idempotency) |
| A8 | **Splitting a file only to meet a line count** — one file per case of a closed enum, or a class per three lines. | the split follows a real cohesion line | [size-cohesion](catalog.md#size-cohesion) |
| A9 | **Re-validating already-typed values deep inside core logic.** | — | [boundary-errors](catalog.md#boundary-errors) |
| A10 | **`patch()` of a concrete import path** as the way to test logic. Inject instead. | testing the composition root itself | [di-boundaries](catalog.md#di-boundaries) |

---

## Writing a project profile

A project declares its profile in a file its `AGENTS.md` / `CLAUDE.md` points
to — conventionally `docs/engineering/code-standards.md`. The pointer is what
makes it discoverable; a profile no top-level instruction file mentions will not
be found, and the default will be applied instead.

The profile lists **deltas only**. Copying the default into the project and
editing it produces two documents that drift; listing the differences keeps the
project's decisions visible and lets the default improve underneath them.

```markdown
# Code standards

extends: agent-toolkit/design-patterns default-profile 1.0

## Tighten
<!-- default rule id → stricter rule. Becomes MUST unless stated. -->

## Relax (with reason)
<!-- default rule id → looser rule, and WHY. A relaxation without a reason is not applied. -->

## Add
<!-- project preferences the default does not cover: libraries, idioms, layout. Give each an id (P1, P2…). -->
```

Resolution, for a reader or the `design-reviewer` subagent:

1. Start from every rule in this file at the version named in `extends`.
2. Apply **Tighten** entries over the rule with the same id.
3. Apply **Relax** entries over the rule with the same id — only those carrying
   a reason.
4. Append **Add** entries as project rules.
5. Anything not mentioned keeps the default.

If `extends` names a version older than this file's, read both and say which
rules changed between them; the project chose its deltas against the old one.

### Example — a fictitious project

```markdown
# Code standards — inventory-service

extends: agent-toolkit/design-patterns default-profile 1.0

## Tighten
- S1 → module soft limit 300 lines, hard limit 500. Our review tool truncates diffs past 500.
- S3 → MUST. Every type crossing a layer is a frozen dataclass; no dicts across layers.
- S7 → MUST. Services never receive a database session, only repositories.

## Relax (with reason)
- S2 → functions up to 80 lines inside `migrations/`. Each migration is a linear
  script read top to bottom once; splitting it hides the order of operations.
- A6 → allowed in `web/` only: the web framework's dependency system is the
  composition root there, and fighting it costs more than it protects.

## Add
- P1 MUST — money is `Money(cents: int, currency: str)`; `float` for amounts is a finding.
- P2 SHOULD — HTTP clients are built with the shared `make_client(base_url, timeout_s)`
  factory, so timeouts and retries (M7) are configured in one place.
- P3 AVOID — new global singletons; the two that exist (`settings`, `logger`) are grandfathered.
```
