# The course books, over MCP

The interaction, UX and visual-design books this machine serves are the first place a rule is
looked up, before memory. They are read **live**, never copied into a prompt: they change.

## Where they are

The plugin connects an MCP server named `books` at `${UI_REVIEW_BOOKS_MCP_URL}`: the machine's own
choice of library, set in the environment Claude Code or Codex starts with. Nothing in this plugin
names it.

Claude Code expands `${VAR}` in a plugin server's `url`; when the variable is unset it still loads
the server with the text unexpanded, and `/mcp` shows it with a warning: the server does not answer.
**When it is unset or does not answer, the review goes on** with the bundled references
([ISO 9241-110](iso-9241-110.md), [WCAG 2.2 on a phone](wcag-on-a-phone.md)). The report says at its
top: *"The books were not consulted: set `UI_REVIEW_BOOKS_MCP_URL`."* Never present a rule as a
book's without its locator.

## The three calls

Always pass `books` to a search: without it the search covers every book of the library.

```text
book_search      {"query": "touch target size", "books": ["human-computer-interaction", "ux-design", "graphic-and-content-design"], "language": "en", "limit": 5}
book_section_get {"book": "human-computer-interaction", "locator": "<file>.md#<section>"}
book_outline     {"book": "ux-design", "depth": 2}
```

The books to search, unless the brief names others: `human-computer-interaction` (usability,
heuristics, accessibility, mobile and multimodal), `ux-design` (research, flows, wireframes,
prototypes, design systems), `graphic-and-content-design` (type, layout, colour, content).

## What may be cited

Each hit has a `kind`:

| kind | use |
|---|---|
| section, definition, theorem | cite it |
| example | an illustration, not a rule |
| exercise, mistake | **never a rule**: their text holds wrong answers on purpose. Open the section they practise instead |

Cite **book, version and locator** (`human-computer-interaction@1.0.0 15-mobile-and-multimodal-interfaces.md#15.1.2`),
never a line. A book passes its own checks for structure, not for every fact: a number that decides
something (a contrast ratio, a size in dp) is followed to the standard the section cites, and the
standard is cited too.

## Sources (read on 2026-12-26)

- <https://code.claude.com/docs/en/mcp>: environment variable expansion in `.mcp.json` (`${VAR}`,
  `${VAR:-default}`, in a server's `url`), and an unset variable left unexpanded with a warning.
