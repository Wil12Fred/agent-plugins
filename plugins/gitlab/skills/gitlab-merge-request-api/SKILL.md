---
name: gitlab-merge-request-api
description: >
  Use when reviewing a GitLab merge request through the REST API or glab — reading its
  diff, discussions, approvals and pipelines, posting a general note, a comment on a
  diff line, replying to or resolving a thread, or approving at a known commit. Gives the
  calls, the SHAs a line comment needs and the traps that land a comment in the wrong
  place. Do not use for tokens, scopes or a 401/404 (use gitlab-api-and-auth), for
  creating or merging merge requests as a release process, for GitHub pull requests, or
  for one project's review conventions — that is the project's own documentation.
---

# GitLab merge requests: what a reviewer needs

Lines marked **[ours]** are engineering advice, not GitLab's statement. Paths below are
under `/api/v4/projects/:id/merge_requests/:iid`, where `:id` is the project id or
`group%2Fproject` and **`:iid` is the number shown in the UI**, not the global `id`.

## Read

| Need | Call | glab |
|---|---|---|
| state, SHAs, pipeline | `GET …/:iid` (`diff_refs`, `sha`, `detailed_merge_status`, `head_pipeline`) | `glab mr view 123 -F json` |
| the diff | `GET …/diffs` (paginated, 20 per page) | `glab mr diff 123 --raw` |
| threads | `GET …/discussions` | `glab mr view 123 --unresolved` |
| approvals | `GET …/approvals` | `glab mr approvers 123` |
| pipelines, commits | `GET …/pipelines`, `GET …/commits` | |

- `GET …/changes` is **deprecated** since 15.7 (removal planned for API v5): use `…/diffs`.
- Diffs are subject to size limits: a file can come back `too_large` or `collapsed`, and
  the old endpoint flags `overflow`. [ours] A review that read a truncated diff has not
  read the change; say so rather than approve.
- `merge_status` is deprecated since 15.6; read `detailed_merge_status`.
- Notes lists include **system notes** by default (`system: true`); pass
  `activity_filter=only_comments` to drop them.

## Write

- **General comment:** `POST …/notes` with `body` (max 1,000,000 characters). A note is
  never attached to a line. `glab mr note 123 -m "…"`.
- **Line comment:** `POST …/discussions` with `body` and a `position`:
  `base_sha`, `start_sha`, `head_sha` (from `diff_refs` or the newest entry of
  `GET …/versions`), `position_type=text`, `old_path` **and** `new_path`, then
  `new_line` for an added line, `old_line` for a removed line, **both** for an unchanged
  line. `glab mr note create 123 --file path --line 42` (or `--old-line`) does this
  against the latest version.
- **Reply / resolve:** `POST …/discussions/:discussion_id/notes`; `PUT
  …/discussions/:discussion_id` with `resolved=true`.
- **Approve:** `POST …/approve`, available on every tier. Pass `sha` = the head you
  reviewed: if the MR moved since, GitLab answers **409** instead of approving code you
  did not read. `glab mr approve 123 --sha <sha>`. `POST …/unapprove` withdraws.

## Traps

- **Stale SHAs.** GitLab does not document what a position with wrong SHAs returns; it
  links a known issue. [ours] Fetch `diff_refs` right before posting, and re-read the
  diff if `head_sha` changed.
- **Wrong line side.** The rule is `new_line` for added, `old_line` for removed, both for
  unchanged. [ours] Derive the numbers from the hunk headers of the diff you read, not
  from the file on disk, and read the note back to confirm where it landed.
- **Duplicates.** A retried script posts the same note twice. `glab mr note create
  --unique` skips an identical body. [ours] Otherwise list notes first.
- **Waiting on the other side.** [ours] A review asked for in Slack, yours to do or yours to
  get, can be watched with the `review-monitor` CLI in this repository (`apps/review-monitor`):
  a line per comment, message or approval by somebody else, until it is merged or closed. One
  marked `judge` was written near the request: decide whether it is about it. Read-only.
- **Approve is not merge.** Approval rules (`approvals_left`, Premium and above) decide
  whether it counts; authors and committers may be barred by project settings.

Detail: [`references/reading-a-merge-request.md`](references/reading-a-merge-request.md),
[`references/notes-discussions-approvals.md`](references/notes-discussions-approvals.md),
[`references/glab-mr.md`](references/glab-mr.md).

## References

- [`references/reading-a-merge-request.md`](references/reading-a-merge-request.md) — single MR fields, diffs and their limits, commits, pipelines.
- [`references/notes-discussions-approvals.md`](references/notes-discussions-approvals.md) — notes, diff positions, threads, approval endpoints.
- [`references/glab-mr.md`](references/glab-mr.md) — `glab mr view`, `diff`, `note`, `approve`.
