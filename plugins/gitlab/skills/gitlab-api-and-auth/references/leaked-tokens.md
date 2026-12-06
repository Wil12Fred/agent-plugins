# Leaked GitLab tokens: automatic response and push protection

## Automatic response to a leaked secret

Applies on GitLab.com, self-managed and Dedicated, **Ultimate only**, and **public
projects only**. It runs on what **pipeline secret detection** reports; the page does not
say push protection triggers it.

| Secret | Action | GitLab.com | Self-managed |
|---|---|---|---|
| GitLab personal access token | revoked immediately, owner emailed | on by default | yes, once an administrator enables revocation (below) |
| AWS IAM access key | AWS notified | yes | manual integration |
| Google Cloud keys and OAuth client secrets | Google Cloud notified | yes | manual integration |
| Postman API key | Postman notified | yes | manual integration |

- Only the `gitlab_personal_access_token`, `_routable` and `_routable_versioned` rules
  trigger revocation.
- Self-managed and Dedicated: an administrator sets
  `secret_detection_token_revocation_enabled` to `true` (API or Rails console; no UI).
- Private projects and lower tiers are not covered.

## Secret push protection

- **Ultimate**, on GitLab.com, self-managed and Dedicated. Runs in the pre-receive hook
  and **blocks the push**, naming commit, file, line and secret type.
- The administrator sets the instance to Disabled, Available (projects opt in) or
  Enforced (all projects, cannot be turned off per project).
- Scans the **diffs** of pushed commits only. Not scanned: binary files, files or diffs
  over 1 MiB, pure renames, the push that creates a repository; pushes changing over
  3,150 paths or 350,000 lines are skipped.
- High-confidence patterns only: personal access tokens with a **custom prefix are not
  detected**.
- Also covers Web Editor, Web IDE, the commits, repository files and GraphQL APIs.
- Skip: `git push -o secret_push_protection.skip_all`, or `[skip secret push protection]`
  in a commit message. Skips are audited; pipeline secret detection still scans afterwards.

## [ours]

- Nothing above covers a private project, a non-Ultimate instance, or a token pasted into
  a ticket or chat. Assume no automatic help: rotate or revoke yourself.
- A rejected push is not a cleanup: the secret is still in the local commit. Rewrite it
  before pushing again, and rotate the token anyway.

## Sources (read on 2026-12-06)

- https://docs.gitlab.com/user/application_security/secret_detection/automatic_response/
- https://docs.gitlab.com/user/application_security/secret_detection/secret_push_protection/
- https://docs.gitlab.com/security/tokens/
