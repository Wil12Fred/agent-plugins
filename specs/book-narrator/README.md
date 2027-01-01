# Book narrator: a worker, and the bookkit command that drives it

Status: **phase 1 done** (2026-12-30): the worker is defined (`workers/book-narrator/`) and checked
with `agent-sessions routes check`. **Phase 2 done** (2026-12-31): `bookkit narrate`
(`apps/bookkit/src/bookkit/narrate.py`, tests in `apps/bookkit/tests/test_narrate.py`, described
in bookkit's README, *Narration*). bookkit names no agent (its layer rule): it asks the worker through
a worker command (`BOOKKIT_WORKER_COMMAND`), and `workers/ask` is the one here, which runs
`codex exec` or `claude -p` with the worker's instructions and schema, not the session manager.

Owner (2026-12-30, translated from Spanish): *a command, in bookkit or the session tools, that takes
the files or sections to narrate as arguments; inside, it structures the request, talks to the model
and waits for its answer, writes each section to its file, checks it with scripts, and when a
section fails, retries only the sections that failed, up to three times: batch one, five passed and
three did not, retry those three; two still fail, retry those two; one still fails, retry it; and
if it still fails on the third retry, write it as it came out. The command takes the model and the
reasoning effort when the model has one. First define the worker, like the tutor's.*

## Phase 1: the worker

One keyed, headless profile of the session manager, like the chat worker and Study Tutor's
`writing-review`: one key per batch, no tool and no MCP server, the answer forced into a JSON
schema. The model and the effort are chosen per request (`agent-sessions` takes `--model` and
`--effort` with each message); the default is `claude:opus`, and a Codex model or the local model
through the gateway may be chosen.

| File | What it is |
|---|---|
| `profile.toml` | The worker: keyed, headless, 3 batches at once, no tools, its empty folder `/var/tmp/book-narrator` |
| `book-narrator.md` | The agent's instructions: what it is sent, what it answers, what matters most |
| `book-narrator.input.schema.json` | **The request** (`book-narrator.request/1`): the book, the narration's language, the book's own guides, and the sections in book order, each with its text, word range, exercise count and, on a retry, its attempt number, the problems found and the last answer |
| `book-narrator.schema.json` | **The answer**: one entry per section, in order, with its locator, a spoken title, paragraphs as lists of sentences, an exercises lead-in and notes |
| `book-narrator.settings.json`, `book-narrator.mcp.json` | No tool is allowed and no server is reachable |

The agent knows no book and no house style. Each request carries the book's narration guides
(a style guide, its version in the narration's language, the settled conventions), so the style is
the content repository's and nothing private lives in this public repository. Paragraphs come as
lists of sentences so the caller can check each sentence, and write the entry in the content
repository's own format.

## Phase 2: `bookkit narrate` (built)

```
bookkit narrate <book> --lang es (--chapter 01-x.md | --section 01-x.md#1.2 ...)
    [--model claude:opus] [--effort high] [--batch 10] [--workers 3] [--until HH:MM]
    [--guide NARRATION.md ...] [--redo] [--dry-run]
```

1. **Build** one request per batch of sections, in book order, as the input schema says.
2. **Send** it to the worker through the session manager (one key per batch, closed after), with the
   model and effort given, and read the answer.
3. **Check** each entry with scripts, never with the model: its locator and order; each sentence at
   most about 200 characters; the word range; every example in another language copied exactly;
   each part in another language marked and introduced as the guides' conventions say; no pointing
   at the page; an exercises lead-in when the section has exercises.
4. **Retry** only the sections that failed, each with its problems and its last answer, up to three
   attempts in all; a section that still fails after the third is written as it came, and listed.
5. **Write** each entry into the book's narration file, with its heading and stamp line, and report
   per section: passed, passed on attempt N, or written with problems.
