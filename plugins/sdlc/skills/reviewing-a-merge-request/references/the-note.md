# The review note: comments, labels, speed, and the note's shape

Further reading (not a step), through any `books` server: book `software-engineering`, sections `7.3.2`
(speed) and `7.3.3` (writing comments).

Unmarked lines restate Google's published engineering practices for code review;
**[ours]** lines are this plugin's method.

## Writing comments

- Be courteous; comment on the code, never on the person.
- Explain why: the practice you are applying, or how the change improves code health.
- Fixing the change is the author's job. Point out the problem; offer a direct suggestion or
  code only when that helps more than a description would.
- Label how much a comment weighs, so the author does not treat everything as mandatory:
  - **Nit:** minor, should be fixed, small impact;
  - **Optional** (or **Consider**): a good idea, not required;
  - **FYI:** not expected in this change, useful later.
- An explanation that only lives in the review tool helps nobody who reads the code later.
  Usually the right answer to "what does this do?" is clearer code, or a code comment.

## Approving with open comments

You may approve while comments are open when the author will clearly address them, when they
are optional, or when they are minor. Say which case applies when it is not obvious. An
approval still means the change meets the bar.

## Speed

Respond within one business day at most. If you cannot review in full, say when you will,
suggest another reviewer, or send the high-level comments first. A change too large to review
promptly should be split; if it cannot be, comment on the overall design quickly.

## [ours] The shape of the note

```
Result: approve | approve with comments | changes requested
        (one line: why)

Blockers
- <file:line> <what is wrong>. Production impact: <who or what breaks, how>.
  Origin: introduced | made worse. Rule: <repository file:line, or the risk class>.

Optional improvements
- Nit: / Optional: / FYI: <...>

Pre-existing, not this change's to fix
- <what>, recorded as PROJ-123.

Done well
- <specific, not "LGTM">

Deploy order (when other repositories are involved)
- <service A> before <service B>; rollback: <...>
```

- [ours] A blocker without a production impact is not a blocker. If you cannot say what breaks,
  it is an optional improvement or a question.
- [ours] A question you need answered is not a blocker either; ask it, and ask for the test that
  answers it.
- [ours] "Approve" is the reviewer's verdict; merging is a separate act and not part of the
  review.

## Sources (read on 2026-12-06)

- <https://google.github.io/eng-practices/review/reviewer/comments.html>
- <https://google.github.io/eng-practices/review/reviewer/speed.html>
- <https://google.github.io/eng-practices/review/reviewer/standard.html>
