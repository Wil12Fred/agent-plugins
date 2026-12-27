# bookkit: what is in progress and what is pending

Status: living list, kept by the session that owns `apps/bookkit`. What lands moves to
[`apps/bookkit/README.md`](../../apps/bookkit/README.md) and leaves this file.

## In progress

- **Narration** (branch `bookkit-narration`, and its checks in `bookkit-narration-checks`):
  a section rewritten for the ear replaces its reading; `narration-check`, `audio-sample`.
  It waits for a pilot to confirm the file format.
- **Reading fixes** (branch `bookkit-reading-fixes`), landed as one batch because each changes
  the spoken text and makes recorded audio stale: formulas (emphasis marks inside one, the
  Unicode minus, a gradient's subscript, a middle dot, brackets, the Spanish "y"), answers
  such as `.5`, a sentence broken by a dropped transcription, and code words a book declares
  to be read in another language.

## Pending

- `skill --check` prints a short diff for each file that differs, not only its name.
- An `--audience` view of a book ignores its narrations.
- `MAYBE` warnings of `spoken-check` still look at text a narration replaced, and not at the
  narration's own.
