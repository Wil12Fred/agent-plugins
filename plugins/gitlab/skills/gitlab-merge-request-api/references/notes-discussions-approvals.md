# Notes, discussions and approvals on a GitLab merge request

## Notes

- `GET …/notes` — `sort` (`asc`/`desc`, default `desc`), `order_by` (`created_at` or
  `updated_at`). Includes system notes unless `activity_filter=only_comments`; system notes
  have `system: true`.
- `POST …/notes` — `body` (required, up to 1,000,000 characters), `internal` (default
  false). GitLab normalises the body, so it may come back different from what was sent.
- Notes are **not attached to lines**; line comments are discussions.

## Discussions

- `GET …/discussions` — each has `id`, `individual_note` and `notes`; line comments are
  `DiffNote` with `position`, `resolvable`, `resolved`, `resolved_by`. 20 per page.
- `POST …/discussions` — `body`, and for a line comment a `position`:

| Field | Value |
|---|---|
| `position[base_sha]`, `[start_sha]`, `[head_sha]` | required with a position; from the newest `GET …/versions` entry (or `diff_refs`) |
| `position[position_type]` | `text` (also `image`, `file`) |
| `position[old_path]`, `position[new_path]` | both required for `text` |
| added line | `new_line` only |
| removed line | `old_line` only |
| unchanged line | `old_line` and `new_line` |

- Multi-line: `position[line_range][start]` and `[end]`, each with `line_code`
  (`<SHA>_<old>_<new>`), `type` (`new`, `old`, omitted for unchanged), `old_line`, `new_line`.
- The page does not state what a wrong position returns; it links a known issue with
  incorrect SHAs.
- Reply: `POST …/discussions/:discussion_id/notes` with `body`.
- Resolve: `PUT …/discussions/:discussion_id` with `resolved=true` (or `false`). Needs
  Developer or higher, or authorship of the change.

## Approvals

| Call | Tier | Notes |
|---|---|---|
| `POST …/approve` | all, incl. Free | `sha` must equal the MR head, else **409**; also 409 if the diff changed since that SHA. `approval_password` when re-authentication is required. 201 with the approval state |
| `POST …/unapprove` | all | removes your approval |
| `GET …/approvals` | all | `approved`, `approved_by`, `user_can_approve`, `user_has_approved`; Enterprise adds `approvals_required`, `approvals_left` |
| `GET …/approval_state` | Premium, Ultimate | per-rule eligible approvers and who satisfied each |

- The caller must be an eligible approver. Project settings (Premium and above) can let
  authors approve their own MR, bar committers, or require re-authentication.

## Sources (read on 2026-12-06)

- https://docs.gitlab.com/api/notes/
- https://docs.gitlab.com/api/discussions/
- https://docs.gitlab.com/api/merge_request_approvals/
