# JIRA Cloud transitions

## List: `GET /rest/api/3/issue/{key}/transitions`

- Returns the transitions the caller can perform **from the issue's current status**.
- `expand=transitions.fields` adds each transition's screen fields (hidden fields are not
  returned), with `required`, `allowedValues`, `schema`, `operations`, `defaultValue`.
- `transitionId` asks for one; an id that does not exist or is unavailable from this
  status returns an **empty list**.
- `includeUnavailableTransitions=true` also lists those failing a condition, with
  `isAvailable`.
- Each transition: `id`, `name`, `to` (target status), `hasScreen`, `isGlobal`,
  `isInitial`, `isConditional`, `isAvailable`.
- Needs *Browse projects*; **without *Transition issues* the list is empty**. 404 when the
  issue is missing or not visible.

## Perform: `POST /rest/api/3/issue/{key}/transitions`

```json
{
  "transition": {"id": "31"},
  "fields": {"resolution": {"name": "Done"}},
  "update": {"comment": [{"add": {"body": {"type": "doc", "version": 1, "content": [
    {"type": "paragraph", "content": [{"type": "text", "text": "Fixed in the release."}]}]}}}]}
}
```

- `transition.id` required. Screen fields go in `fields` (set a value) or `update`
  (operations such as `add`); a field may not appear in both.
- **204** on success.
- **400**: no transition, no permission, a field not on the transition screen, a field in
  both `fields` and `update`, or otherwise invalid. 404 issue missing or not visible;
  409 conflicting update; 413 a per-issue limit (comments, worklogs, attachments, links).
- `preferFieldAssociatedErrors=true` (experimental) moves more errors into `errors` by field.
- Needs *Browse projects* and *Transition issues*.
- Editing an issue with `PUT /rest/api/3/issue/{key}` ignores transitions.

## [ours]

- List with `expand=transitions.fields` first, fill every `required: true` field the
  screen has, then post. Read the issue back to confirm the status changed.
- Match transitions by `to` status as well as by name: two transitions can share a name.

## Sources (read on 2026-12-06)

- https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/
- https://developer.atlassian.com/cloud/jira/platform/swagger-v3.v3.json
