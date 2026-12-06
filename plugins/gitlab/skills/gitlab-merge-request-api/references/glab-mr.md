# glab mr for a reviewer

An MR is named by number (`123`), source branch (`feature-x`), or URL. With no argument,
the MR of the checked-out branch is used. `-R group/project` targets another project.

| Command | Useful flags |
|---|---|
| `glab mr view` | `-c` comments, `--unresolved` / `--resolved` (imply `-c`), `-s` system activity, `-F json` with `--jq`, `-p` / `-P` paging |
| `glab mr diff` | `--raw` for an unmodified patch, `--color never` |
| `glab mr note create` (default of `glab mr note`) | `-m` text; `--file` with `--line N` or `--line A:B` (new side) or `--old-line N` (removed line) for a diff comment on the latest version; `--reply <discussion id or 8-char prefix>`; `--internal`; `--resolvable=false`; `--unique` skips an identical body (not with `--attach`, `--file`, `--reply`) |
| `glab mr note resolve` / `reopen` | resolve or reopen a discussion |
| `glab mr approve` | `-s, --sha` must match the MR head |
| `glab mr revoke` | withdraw your approval |
| `glab mr approvers` | who can approve |
| `glab mr checkout` | check out the MR branch locally |

`--line` and `--old-line` cannot be combined, and both need `--file`.

## [ours]

- `glab mr view -F json` and `glab mr diff --raw` are the parseable forms; the text forms
  are for people.
- Approve with `--sha` set to the head you actually read.

## Sources (read on 2026-12-06)

- https://docs.gitlab.com/cli/mr/
- https://docs.gitlab.com/cli/mr/view/
- https://docs.gitlab.com/cli/mr/diff/
- https://docs.gitlab.com/cli/mr/note/
- https://docs.gitlab.com/cli/mr/note/create/
- https://docs.gitlab.com/cli/mr/approve/
