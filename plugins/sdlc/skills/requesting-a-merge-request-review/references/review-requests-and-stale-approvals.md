# Review requests and stale approvals on the two big forges

Unmarked lines restate the cited sources; **[ours]** lines are this plugin's application to
choosing and re-asking reviewers.

## Asking for a review

- **GitLab.** The author sets reviewers in the merge request's "Reviewers" section or with the
  `/assign_reviewer` quick action; the merge request then appears in the reviewer's review
  requests. After changes the author can **re-request a review**: the "Re-request a review"
  icon next to the reviewer's name, or `/request_review @user`. That creates a new to-do item
  and sends a notification email.
- **[ours]** Use the reviewer field (and the re-request after a rework) *and* a direct
  message: the field records who was asked, the message makes sure they saw it.

## Do approvals survive a push?

- **GitLab.** "Remove all approvals when commits are added to the source branch" is **on by
  default**: an approval is removed when more changes are added after it. A project can clear
  it ("Keep approvals"), or remove only the approvals of Code Owners whose files changed.
  These settings are Premium and Ultimate.
- **GitHub.** "Dismiss stale pull request approvals when new commits are pushed" is an
  **optional** branch-protection setting: unless it is enabled, an approval stays on the pull
  request after a push. A related option, "Require approval of the most recent reviewable
  push", requires someone other than the last pusher to approve.
- **[ours]** So whether an old approval still *shows* depends on a per-project setting you
  usually cannot see as the author. Do not read the badge: check which commit each approval
  was given on, and treat an approval older than the last rework as missing.

## Sources (read on 2026-12-09)

- <https://docs.gitlab.com/user/project/merge_requests/reviews/>
- <https://docs.gitlab.com/user/project/merge_requests/approvals/settings/>
- <https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches>
