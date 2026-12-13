---
name: sdd-checklist
description: >
  Use to test how well the requirements of a change are written in one area (security, data,
  experience, performance, an API) before building it: writes questions about the spec, such as
  whether a failure case is defined, never about the code. Do not use to ask the user the missing
  answers (`sdd-clarify`), to compare documents or code with the spec (`sdd-analyze`), or as a QA
  test plan.
---

# A checklist for the requirements

Unit tests for what is **written**, not for what is built.

| Yes | No |
|---|---|
| Is it defined what happens when the payment provider does not answer? | Check that the timeout works |
| Is "recent orders" given a number of days? | Test the orders list |
| Do AC-2 and AC-5 ask for the same limit? | The limit is enforced |

**Which change.** The folder named in the request; else the one whose ticket or name matches the
branch; else the only one not done under `specs/`. Two candidates: ask. Say which one is used.

## 1. Choose the area

The one named in the request. If none is, go through the characteristics of `iso-quality-model` (and its
data-quality ones when data is written, moved or imported), so that none is forgotten: for each, one
line on whether this change could do harm there. Propose the one or two where it could do most, and
ask only if it is not clear. One file per area, named in plain words (`security`, `data`), not one
per characteristic.

## 2. Write the questions

Read the spec, the plan when it exists, and the rules. Ten to twenty questions that matter, not forty:
near-duplicates are merged. Each one asks whether something is complete, clear, consistent, measurable,
or covers failure, recovery and limits, and ends with where it looks:

```
- [ ] CHK004 Is it defined who may export, and what the others see? [Gap]
- [ ] CHK005 Is "immediately" given a time? [Spec AC-3]
```

Write them in `specs/<folder>/checklists/<area>.md`, from the
template below. If the file exists, add after the last number;
never delete or renumber.

## 3. Leave them unticked

The boxes belong to whoever reviews: ticked means *the requirement is well written*, not *it is done*.
Evaluate them only if asked, and then say for each one the line of the spec that answers it.

Report the file, the area and the three most serious gaps. Next: `sdd-clarify` for what is missing.

## Template: `checklists/<area>.md`

````markdown
# <Area>: are the requirements ready?

Spec: [spec.md](../spec.md). Written: <YYYY-MM-DD>

Ticked by the reviewer. Ticked means the requirement is well written, not that it is built.

## <Completeness | Clarity | Consistency | Failure cases | Limits>

- [ ] CHK001 <question about what is written>? [Spec AC-n | Gap]
````

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
