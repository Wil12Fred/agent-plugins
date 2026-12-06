# Atlassian Document Format (ADF)

## Root

`{"type": "doc", "version": 1, "content": [...]}`. `version` appears only at the root. An
empty `content` array is a valid document.

## Nodes

- **Block nodes** have `content`; **inline nodes** do not. `type` is always required;
  `attrs` and `marks` are optional unless a node says otherwise.
- Top-level blocks: `paragraph`, `heading`, `bulletList`, `orderedList`, `codeBlock`,
  `blockquote`, `panel`, `rule`, `table`, `mediaGroup`, `mediaSingle`, `expand`, and others.
- Child blocks: `listItem`, `tableRow`, `tableHeader`, `tableCell`, `media`, `nestedExpand`.
- Inline: `text`, `mention`, `emoji`, `hardBreak`, `inlineCard`, `date`, `status`,
  `mediaInline`.
- Marks: `strong`, `em`, `code`, `link`, `strike`, `underline`, `subsup`, `textColor`, `border`.
- The published JSON schema may accept nodes that a given product does not; the per-node
  pages are the authority.

## Per node

| Node | Rule |
|---|---|
| `heading` | `attrs.level` 1–6, inline content |
| `bulletList` / `orderedList` | contain `listItem` |
| `listItem` | contains one or more of `paragraph`, `bulletList`, `orderedList`, `codeBlock`, `mediaSingle`; nesting a list inside an item nests the list |
| `codeBlock` | one or more `text` nodes **without marks**; optional `attrs.language` (unknown or `text` renders plain) |
| `table` | one or more `tableRow`; optional `isNumberColumnEnabled`, `layout`, `width`, `displayMode`; web and desktop only, **no mobile rendering**; in JIRA width and layout are ignored |
| `mention` | `attrs.id` required: the Atlassian **account ID**; `attrs.text` optional, shown text including `@`; optional `accessLevel`, `userType` |
| `link` mark | `attrs.href` required; optional `title` |
| `media` | parent `mediaGroup` or `mediaSingle`; `attrs.id` (media services id), `attrs.type` (`file` or `link`) and `attrs.collection` are listed as required; `width`/`height` optional but needed inside `mediaSingle` to display |
| `mediaSingle` | exactly one `media`; `attrs.layout` required (`center`, `wrap-left`, `wide`, …); for one item shown in full |
| `mediaGroup` | for a list of attachments |

## [ours]

- Validate a body before sending by rendering it locally (`jiractl adf`) or posting to a
  scratch issue; the 400 for a malformed tree rarely points at the node.
- jiractl's `media_card` builds a `mediaGroup` with `type: file` and sets `collection`
  only when given, although the media page lists `collection` as required. If an
  embedded card does not render, check this first.

## Sources (read on 2026-12-06)

- https://developer.atlassian.com/cloud/jira/platform/apis/document/structure/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/nodes/mention/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/nodes/codeBlock/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/nodes/table/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/nodes/listItem/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/nodes/media/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/nodes/mediaSingle/
- https://developer.atlassian.com/cloud/jira/platform/apis/document/marks/link/
