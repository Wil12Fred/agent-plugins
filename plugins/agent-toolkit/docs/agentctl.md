# agentctl

```bash
uvx --from plugins/agent-toolkit agentctl --help
```

| Command | Answers |
|---|---|
| `agentctl detect [path]` | which practices this repository has adopted, each with the paths that prove it |
| `agentctl rules [path]` | which rules this repository declared for **itself** — scope, exceptions, and with `--check` the ones that can be measured, plus the count of files each weighed |
| `agentctl portable [path]` | which code is **not** about this project and could move to a shared repo — with `--target`, which of it is already there and was copied rather than moved. Exits 7 on a duplicate |
| `agentctl strays [path]` | which executables sit outside the code directory, and which are declared exceptions rather than nobody's decision. Exits 7 when anything is undeclared |
| `agentctl clipboard copy` | put text on the clipboard **and verify it landed** |
| `agentctl android …` | boot a headless emulator, screenshot it, tap, type, read logcat, install an APK |
| `agentctl dev pdf\|pptx\|css\|mermaid` | extract a PDF's pages and images, **print HTML to PDF**, read and edit a PowerPoint deck, combine SVGs into a sprite, hue-shift a stylesheet, render Mermaid without a browser |
| `agentctl drive deliver` | split a deck per task and publish `<ticket>/<task>/` to a Drive folder, from a JSON plan |
| `agentctl registry validate\|render\|status\|context <file>` | a project's declared agent sessions: who exists, what each owns and must never do, who hands off to whom, and which are live per `claude agents --json`. `status` exits 7 when an `ensure`/`verify` session is missing or duplicated, 2 when liveness is unknown |
| `agentctl commits message\|range\|pre-push\|specs\|install` | whether each commit names its spec, and whether that spec is done before it reaches a protected branch, as the repository's `[commits]` table says. Exits 7 on a problem. Guide: [`commits-and-specs.md`](commits-and-specs.md) |
| `agentctl mcp` | serve `detect` and `strays` as MCP tools over stdio |

Every command takes `--json` and answers with exactly one envelope, so a script
gets structured output and a meaningful exit code from the same binary a person
reads.

**The MCP server is read-only, and only four commands are on it.** `detect`,
`rules`, `portable` and `strays` read a repository and nothing else, so there is no `--allow-writes` to
grant — a stronger property than a guarded write and a cheaper one to verify.
`android tap` and `android text` obviously *do* act on a device, which is why
they are CLI-only: an agent that can type into a phone is a different trust
decision from one that can read a directory, and it should be made on purpose
rather than inherited.

## Why `detect` exists

A model asked *"does this repository do spec-driven development?"* answers
confidently either way. A filesystem check answers with a path or with nothing.

That matters because **a rule the project never adopted is not a finding**.
Pointing an auditor at a microservice and having it report that the service does
not follow practices it never claimed to is noise, and noise is how an auditor
teaches people to ignore it — including on the day it is right.

```
$ agentctl detect ~/some-service
code roots: .

  [ no] spec-driven
  [ no] debt-register
  [yes] agent-tooling  (.claude)
  [yes] declared-gates  (.gitlab-ci.yml)
  [yes] content-roots  (docs)

3 adopted, 3 not applicable
```

## Why `portable` exists

A repository accumulates two kinds of code and stops telling them apart. Some
encodes what the business does; the rest is mechanism — a screenshot driver, a
parallelism calculator, a git hook — that would work anywhere. The second kind
is invisible, because it lives in the same directories as the first and nobody
re-reads a helper that already works.

```
$ agentctl portable . --target ~/src/shared --expect-language english

measured against 24 project term(s) from .agent-rules.toml
201 code file(s) weighed, 48 candidate(s)

  [DUPLICATE] src/jira/adf.py  (407 lines)
      already in the target as apps/jiractl/src/jiractl/adf.py
  [portable ] tools/shot.mjs  (121 lines)
  [after-edit] tools/lib/launch.mjs  (31 lines)
      comments read as spanish; the target repository requires english
```

The test is mechanical: how many of a file's lines name the project, using the
vocabulary declared in `.agent-rules.toml`. "Does this feel reusable?" gets a
confident answer either way; "how many of these 121 lines name the company" has
one answer and a reader who disagrees can go and count.

**The duplicates are the point.** Extraction by copying instead of moving fails
*silently* — both copies work, so nothing breaks, and the divergence surfaces
when a fix made in one does not reach the other. Getting that check right took
three passes, each defeated by a real file:

- **imports are excluded from the hash**, because a copy is repointed at the new
  namespace on its way out;
- **docstrings and comments are excluded too**, because taking the project's
  name out of the prose is the whole point of extracting it — one 407-line
  module was identical in every statement and differed in two docstring lines;
- **a duplicate bypasses the portability threshold**, because the copy left
  behind keeps accreting project references. The more diverged it is, the more
  important the finding, and the more certainly a threshold drops it.

Import lines are also counted apart from a file's substance in the report, since
they are a rename rather than a rewrite: "6 mentions" for a file needing one
mechanical edit reads like a file nobody should touch.

## Why `rules` exists

`detect` answers what a repository has *adopted*. `rules` answers what it has
*decided*, and no directory listing reveals that. "Every identifier and comment
is English, except text quoted into a ticket or a chat message" is a decision
somebody made; until it is declared, an auditor audits against its own defaults
instead of the project's.

```toml
# .agent-rules.toml
[[rule]]
name = "english-everywhere"
kind = "language"
expect = "english"
rule = "Comments, docstrings and identifiers are English."
exempt = ["specs/**", "**/jira-*.md", "**/slack-*.md"]
why = "Reviewers do not share one first language; quoted ticket text keeps its own."
```

Three properties it is built around, each one a way this normally goes wrong:

- **An exception is part of the rule.** `exempt` wins over `applies_to`, because
  an exception is written to carve something out; resolving the overlap the
  other way makes every exception silently inert.
- **`checked: 0` is not a pass.** Every run reports how many files each rule
  actually weighed. Without that number, "no violations" over an empty set looks
  exactly like a clean repository.
- **What cannot be measured is named, not skipped.** A `naming` or `process`
  rule is returned as text with its scope, and listed under `unmeasurable`, so
  the auditor reads it by hand instead of inheriting a silent pass.

Only `language` is measured today, by word frequency over **comments and
docstrings** — not identifiers, where keywords and library names dominate the
ratio and report a thoroughly Spanish file as English. Files with too little
text return a third answer, *not enough to judge*, distinct from both verdicts.

## Why `android` is here

It is the one part of a mobile toolchain that is not about any particular app:
boot an emulator, look at a screenshot, tap, type, read the log. It came from a
repository where it drove one company's Flutter app; what was portable was the
adb layer, and what was not — the login flow, the coordinate map of specific
screens — stayed behind.

Three things it handles that silently corrupt a run otherwise:

- **coordinates are AVD-native**, so a tap read off a screenshot rendered
  smaller misses every target by the same ratio, which looks like the app
  ignoring you;
- **`adb shell input text` runs through the *device's* shell**, which eats
  `$ & ( ) ; ' "`. That corrupted a password once and the app answered "wrong
  credentials", indistinguishable from actually having the wrong one;
- **the soft keyboard shifts the layout**, so the tap after a type lands
  somewhere else unless the keyboard is hidden first.

Nothing is guessed: no default AVD, no default package filter, no default
project. Each refuses and names the variable.

## Why `dev pptx` takes no dependency

A `.pptx` is a zip of XML, so reading one, pulling its artwork out and running a
find/replace over it are stdlib. The library people reach for, `python-pptx`, is
the right answer for *authoring* — adding slides, creating shapes, moving things
on a canvas — and the wrong thing to make every installing project carry for the
four operations here. It is used in this repository, once, as an independent
judge: it opens the edited deck in the test that proves the output is valid.

`export` is the one that gets used most: a deck becomes a folder with `index.md`,
`images/` and a manifest, so a requirement delivered as a `.pptx` can live in a
repository and be read, grepped and diffed like anything else in it. `html` is the one that earns its keep on a review deck: it lays the slides out
from the geometry the file already carries — each shape records its own offset and
extent in EMU, so placing them is unit conversion, not layout. Pictures, text with
its per-run size and colour, the connectors a reviewer points arrows with, groups
with their child-space transform, and the background inherited from the layout or
master. Chain it into `dev pdf from-html` and a 27-slide deck becomes a 27-page
PDF **with no LibreOffice at all**. It is an approximation and names its limits:
tables, charts and SmartArt are drawn as a labelled outline rather than dropped,
and text reflow is the part only a real engine does.

`pdf` is the other half of the same job — `export` gives you a deck's
*content* as markdown, `pdf` gives you what the slides *look like*, which is what
you want when the deck is a design review and the layout is the message. It is the
one command here that is not stdlib, because it needs a layout engine rather than a
parser; it drives LibreOffice and refuses by name when that is absent, with no
pure-Python fallback on offer — a substitute renderer produces a document that is
not what the deck looks like, and the reader cannot tell by looking.
`--images-dir` sends the images
somewhere gitignored while `index.md` keeps linking to them, and `--colors 256`
is the flag to reach for before `--max-width` — on a real 27-slide deck it took the
exported images from 20 MB to 7.4 MB **without losing a pixel of resolution**, and
resolution is what keeps an annotation readable.

Three properties of the format cost time if you assume otherwise, and each is
handled rather than documented:

- **`slide7.xml` is not the seventh slide.** Part names are assigned at creation
  and never renumbered, so any reordered deck disagrees with itself. The order
  is in `presentation.xml`, and `inspect` reads it from there.
- **`ppt/media/` is not the slides' artwork.** It holds every part's, the master
  and layouts included — which is where a client's logo almost always is. A flat
  listing over-reports; per-slide attribution loses the logo. Both are reported,
  separately.
- **A sentence is not a run.** PowerPoint splits a paragraph at every formatting
  change and at boundaries nothing on screen reveals, so `Total: 42` is
  routinely three runs and a per-run find/replace misses text that is plainly
  visible.

That last one has a second half, and only a real deck revealed it. Matching has
to see the joined paragraph; *writing* does not. Collapsing every multi-run
paragraph onto its first run's formatting flattened five paragraphs of a
27-slide deck that needed nothing of the sort — so the change goes into the
individual runs whenever that gives the same answer, and only a match that truly
crosses a boundary pays. The report names the ones that did.

The same deck produced the other bug worth recording: `identify` was being asked
for the dimensions of a 93 MB embedded mp4, so ImageMagick decoded the video and
the extraction did not return in two minutes. It read as a hang rather than as a
wrong answer. Rasters are now an allow-list, `-ping` stops at the header, and a
timeout backstops the rest — 1.2 seconds for the same 37 assets.

## Why `drive deliver` works from a plan

A review deck covers a whole ticket; whoever picks up one task should find that task's
slides and nothing else. So the input is a JSON plan saying which slides of which decks go
with which task, and `drive deliver` builds `<ticket>/<task>/` under a folder you name:

```bash
agentctl drive deliver plan.json --work-dir /tmp/deliver                 # dry run: splits, uploads nothing
agentctl drive deliver plan.json --work-dir /tmp/deliver --confirm-write # creates the folders and uploads
```

- **The dry run still splits every deck.** A plan naming a slide the deck does not have must
  fail before anything reaches a shared drive, not halfway through it.
- **It is safe to run again.** Folders are looked up before they are created, and a file whose
  name is already there is updated, not added: Drive will hold two files with one name in a
  folder, and that is how somebody opens the stale one.
- **The cut follows relationships, and the size is the proof.** A slide points at a layout,
  which points at a master and a theme, and at its own media and notes. Copying only the slide
  gives a file PowerPoint calls corrupt; following every relationship and dropping what is
  unreachable is what made a four-slide cut of a 223 MB deck weigh 1.9 MB.
- **A big asset lands in every cut whose slides use it.** A video on a slide three tasks need
  is uploaded three times. That is correct: removing it would leave a picture pointing at
  nothing. Give the task fewer slides, or send the asset once on its own.

### A packet Drive will not open, and nothing says so

Drive converts an upload to its own format only up to a size, which `about.maxImportSizes`
reports (read on 2026-08-21): Slides from `.pptx` 100 MB, Sheets from `.xlsx` 100 MB, Docs from
`.docx` 10 MB, Drawings 2 MB. Over it, the file uploads and appears in the folder, and the
person it was cut for clicks it and gets nothing.

Splitting by slide does not help when one slide is the weight. `dev pptx split --stub-media-over
MB` empties every media part above that size and keeps the part, because a relationship
pointing at nothing is what PowerPoint calls corrupt. When the weight is many images, cut the
packet in two by slide range.

**Verify by converting, not by weighing.** Under the limit is a different claim from *opens*.
Upload one copy asking for the conversion (`mimeType:
application/vnd.google-apps.presentation` in the metadata) and read the answer: if its
`mimeType` is that one, the deck opens. Delete the test copy.

## Why `clipboard copy` is not one line of shell

Handing a value to a human through the clipboard is the one operation where "the
command exited 0" is worthless evidence. On X11 a selection lives only while the
owning process does, so setting it and exiting leaves the clipboard **empty**,
and the failure is invisible until somebody pastes. It has happened: an SSH key
handed over this way arrived as a blank entry.

So the backend is chosen by what is actually running — KDE's Klipper first,
because it takes ownership itself and keeps the entry in history — and the write
is read back wherever a backend can be read back. Non-ASCII goes through the raw
UTF-8 targets rather than the convenience API, which eats accents.
