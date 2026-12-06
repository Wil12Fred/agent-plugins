---
name: iso-quality-model
description: >
  Use when a review finding, an acceptance criterion, a gate or a debt entry needs to name
  which kind of quality it is about — the nine product-quality characteristics of
  ISO/IEC 25010:2023 and their subcharacteristics, or the fifteen data-quality
  characteristics of ISO/IEC 25012 — and when checking a list of non-functional
  requirements for gaps. Do not use as a substitute for the standards' own text (it names
  and paraphrases, it does not reproduce), for building a debt ratchet
  (`agent-toolkit:measuring-technical-debt`), or for deciding whether a finding blocks a
  merge request (`reviewing-a-merge-request`).
---

# The ISO quality models as a checklist

The two models give review and gating a shared vocabulary. A finding that says
"Reliability → Recoverability" is easier to weigh, file and count than one that says
"this feels fragile".

- **Product quality**: ISO/IEC 25010:2023, nine characteristics. It replaced the 2011
  edition, whose product model had eight and which also held a quality-in-use model that the
  2023 edition no longer contains.
  [`references/iso-25010-2023.md`](references/iso-25010-2023.md)
- **Data quality**: ISO/IEC 25012, fifteen characteristics in two views, inherent and
  system-dependent. [`references/iso-25012.md`](references/iso-25012.md)

## How to use it [ours]

- **Name, do not grade.** The models are a reference vocabulary, not a score. Writing
  "Security: 3/5" without a defined measure invents a measurement.
- **One characteristic per finding.** If a finding touches two, it is usually two findings
  with different owners.
- **Gap check, not scorecard.** For a feature, walk the nine characteristics and ask whether a
  requirement or a test covers each that matters. "Not applicable" is a valid answer; silence is
  not.
- **Data changes get the 25012 pass.** A migration, an import, a backfill or a new integration
  is a data-quality event: accuracy, completeness, consistency and currentness of what is
  written; traceability of who changed it.
- **Cite the edition.** The 2011 vocabulary is still common in templates and tools. Mixing
  editions in one checklist gives one thing two names.
- The names are the standard's; the one-line meanings in the references are paraphrases from a
  public summary, not the normative definitions. Where a definition decides an argument, read
  the standard.
