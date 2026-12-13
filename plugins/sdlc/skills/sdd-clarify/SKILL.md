---
name: sdd-clarify
description: >
  Use when a spec exists but something in it is vague, missing or contradictory: finds the gaps
  that would change the work, asks up to five questions one at a time with a recommended answer,
  and writes each answer into the spec. Run it before planning. Do not use without a spec
  (`sdd-explore`, `sdd-specify`), or to grade the wording of requirements (`sdd-checklist`).
---

# Clarifying a spec

**Which change.** The folder named in the request; else the one whose ticket or name matches the
branch; else the only one not done under `specs/`. Two candidates: ask. Say which one is used.

## 1. Find the gaps

Read `spec.md` and the rules. Start from the `[NEEDS CLARIFICATION]` marks, then look for what is
missing or vague in:

- scope, and what is out; who uses it and with which permissions;
- data: identity, states, volume, what happens to what already exists;
- the flow: empty, error and repeated cases; two people at once;
- quality: speed, availability, privacy, what is logged;
- other systems: what happens when they fail; compatibility;
- words: two names for one thing; adjectives with no number ("fast", "simple").

Answer from the code or the docs what they can answer. Keep a question only if its answer would change
the scope, the data, the tests or the experience. **How to build it is not asked here.**

## 2. Ask, one at a time

Five at most, the costliest to get wrong first. Each one:

- is a whole question that makes sense without having read the spec, then one line on why it matters;
- offers two to four options, the recommended one first with its reason, and accepts any other answer.
  Use the agent's question dialog when it has one;
- moves on only when the answer is clear. Stop when the user says so or nothing important is left.

If nobody present can decide, keep the mark and name who can. Do not decide for them.

## 3. Write each answer at once

After each answer, change the part of the spec it affects: behaviour, criteria, scope. Replace the
text it contradicts; do not leave both. Remove the mark, and add a dated line under `## Clarifications`:
question, answer, who gave it.

If an answer changes an already approved spec, say it needs approval again.

Report what was settled, what stays open and who holds it. Next: approval, then `sdd-plan`.

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
