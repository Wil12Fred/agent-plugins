---
name: design-patterns
description: >
  Use before writing or restructuring code — choosing a structure, adding a
  module, class, client or CLI command, wrapping an external API, deciding
  whether an abstraction, interface, factory or event is warranted, or where a
  rule, a query or a retry should live. Applies the project's own design profile
  if the repository declares one, else a recommended default (MUST / SHOULD /
  AVOID with thresholds), and a catalog giving each pattern's signal, its
  over-engineering signal, a minimal Python and TypeScript shape and its testing
  consequence. Do not use for checking whether a claim or test result was
  actually verified (that is `verifying-a-claim`), for debt metrics and
  ratchets (`measuring-technical-debt`), or for reviewing a finished diff
  against the profile — delegate that to `@agent-agent-toolkit:design-reviewer`.
---

# Design patterns at authoring time

An agent without guidance picks structure two ways: from training, which leans
toward whatever patterns were most written about, and by imitating the code
nearest the cursor, which copies its mistakes as faithfully as its virtues. Both
produce the same two failures, in opposite directions:

- **too little structure** — business rules in a CLI command, `datetime.now()`
  inside logic, a default hostname "for convenience", retries on a `POST`;
- **too much** — an interface with one implementation, a factory class around a
  constructor call, an event bus with one listener, a helper extracted from two
  lines that only looked alike.

This skill is the check you run **before** writing, so neither happens. It is a
decision procedure, not a style guide: every rule names the signal that triggers
it, and the signal that it would be over-engineering.

---

## The procedure

### 1. Find the effective profile

**(a) The project's profile, if it declares one.** Look for a pointer in the
repository's top-level instruction files — `AGENTS.md`, `CLAUDE.md`, a
constitution — to a code-standards document. The convention is
`docs/engineering/code-standards.md`, but **the pointer wins over the
convention**: a file nobody points at is not a declaration.

```bash
grep -niE 'code.standards|design.profile|extends: agent-toolkit/design-patterns' AGENTS.md CLAUDE.md 2>/dev/null
```

**(b) Otherwise, the default.** Apply [`references/default-profile.md`](references/default-profile.md)
as written. Say so in what you hand back: *"no project profile found; applied the
default 1.0"*. A reader who disagrees needs to know which rules you thought applied.

**(c) For the specific decision, the catalog.** [`references/catalog.md`](references/catalog.md)
has one entry per pattern: problem, *needed when*, *not when*, minimal Python and
TypeScript shape, testing consequence, the anti-pattern it replaces, and a public
source. Read **"not when" first** — most pattern damage is a pattern applied early.

### 2. How a project profile inherits

A project profile lists **only its differences**, under a header naming the
default it extends:

```
extends: agent-toolkit/design-patterns default-profile 1.0
```

- **Tighten** — a default rule id made stricter (a lower line limit, a SHOULD
  promoted to MUST).
- **Relax (with reason)** — a default rule id loosened, *with the reason*. A
  relaxation without a reason is not applied; it is indistinguishable from a
  typo.
- **Add** — project preferences the default has no opinion on (a library, an
  idiom, a layout), each with its own id.

Everything the profile does not mention falls back to the default. When the
project and the default disagree, the project wins — it is the one that knows
its constraints. When the code around you disagrees with **both**, the profile
still wins: imitating nearby code is exactly the habit this skill replaces.
Note the discrepancy rather than spreading it.

The template and a filled example are at the end of the default profile.

### 3. Decide, then write

For the change in front of you, answer these in order. Each points at a catalog
entry; stop at the first that changes your plan.

1. **Where does each piece live?** Parsing at the entry point, rules in a
   service, persistence in a repository, vendor calls in an adapter
   ([layering](references/catalog.md#layering)). A rule you are about to put in
   a handler or CLI command belongs one layer in.
2. **What does it touch that is not deterministic?** Transport, DB, clock,
   random, filesystem — inject each at the boundary
   ([di-boundaries](references/catalog.md#di-boundaries)).
3. **What configuration does it need, and what happens when it is missing?**
   Refuse and name the variable; no default host, account or scope
   ([fail-fast-config](references/catalog.md#fail-fast-config)).
4. **Does it write anything shared or destructive?** Plan / apply with dry-run
   by default ([command](references/catalog.md#command)).
5. **Does it cross a network?** Timeout always; retry only if idempotent
   ([retry-idempotency](references/catalog.md#retry-idempotency)).
6. **Are you about to add an abstraction?** Count: is there a second
   implementation or a test double *in this change*
   ([interface-rule](references/catalog.md#interface-rule))? Is this the third
   copy ([rule of three](references/catalog.md#yagni-kiss-dry))? If not, write
   the concrete thing.
7. **What crosses a layer?** Make it immutable and typed
   ([value-object](references/catalog.md#value-object)).
8. **How will it be tested?** If the answer needs `patch()` on an import path,
   the structure is wrong — go back to step 2.

### 4. Say what you decided

When the structure is a choice a reviewer could question, put the rule id in the
commit message or a short comment: *"concrete class, no Protocol yet — A1, one
implementation"*. A decision with its reason survives review; one without it
gets relitigated.

---

## What this skill does not do

- **It does not review.** For a finished diff or path, `@agent-agent-toolkit:design-reviewer`
  applies the same profile read-only and returns ranked findings.
- **It does not override the language or framework idiom.** If a framework
  requires subclassing or has its own DI, follow the framework and say so.
- **It does not license refactoring unrelated code.** Apply it to what you are
  writing. Violations you notice elsewhere are a note, not a diff.
