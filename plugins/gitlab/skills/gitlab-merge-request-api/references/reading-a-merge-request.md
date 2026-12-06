# Reading a GitLab merge request

`:iid` is "the internal ID of the merge request" (the number in the UI); `id` in the
response is the instance-wide id.

## `GET /projects/:id/merge_requests/:iid`

- `diff_refs` — of the latest diff version; empty right after creation, filled
  asynchronously:
  - `base_sha`: merge base of source and target;
  - `start_sha`: target branch commit the diff starts from, usually `base_sha`;
  - `head_sha`: latest commit of the source branch.
- `sha` — head commit of the source branch.
- `detailed_merge_status` — replaces `merge_status`, deprecated in 15.6.
- `has_conflicts` — `true` means it cannot merge.
- `head_pipeline` — preferred over the deprecated `pipeline`.

## Diffs

| Call | Notes |
|---|---|
| `GET …/diffs` | `page`, `per_page` (20), `unidiff`. Per file: `old_path`, `new_path`, `diff`, `new_file`, `renamed_file`, `deleted_file`, `collapsed`, `too_large`, `generated_file` |
| `GET …/raw_diffs` | one raw diff; same limits; counts toward the diff read rate limit |
| `GET …/changes` | deprecated in 15.7, scheduled for removal in API v5; `overflow: true` when limits cut it; `access_raw_diffs` bypasses database limits, not Gitaly's |

All are subject to merge request diff limits; past them the results are limited.

## Other

- `GET …/commits` — commits with title, message, author, trailers, `web_url`.
- `GET …/pipelines` — `id`, `sha`, `ref`, `status`, paginated.
- `GET …/versions` — diff versions, newest first; each carries `base_commit_sha`,
  `head_commit_sha`, `start_commit_sha`.

## [ours]

- Check `too_large` and `collapsed` on every file before calling a review complete.
- Match the pipeline's `sha` to `diff_refs.head_sha`: a green pipeline on an older commit
  says nothing about the current one.

## Sources (read on 2026-12-06)

- https://docs.gitlab.com/api/merge_requests/
- https://docs.gitlab.com/api/discussions/
