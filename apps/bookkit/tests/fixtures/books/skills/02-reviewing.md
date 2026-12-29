---
type: how-to
---
# <a id="2"></a>2 Reviewing

How a change is read and judged.

## <a id="2.1"></a>2.1 Reviewing a change

A review reads the change, runs it and writes the verdict. The words are in
[section 1.1](01-basics.md#1.1); each finding is scored on
[the severity scale](#2.1.2).

| Step | What you read | Minutes |
|---|---|---|
| Read | the description, then the diff | 10 |
| Run | the tests the change adds | 5 |
| Write | the verdict | 5 |

Fetch the change and run its tests:

```bash
git fetch origin change/42
git diff --stat main...FETCH_HEAD
make test   # every suite, offline
```

```spoken
Fetch the change, list what it touches, and run every suite.
```

```procedure
id: review-a-change
title: Review a change
preconditions:
  - {id: p-access, text: "Read access to the repository."}
steps:
  - {id: s-read, text: "Read the description, then the diff.", check: "You can say in one line what it changes."}
  - {id: s-run, text: "Run the tests it adds."}
  - {id: s-verdict, text: "Write the verdict, each finding with its severity."}
result: The change has a verdict, with its reasons.
source: the review guide of chapter 2
checked: 2026-11-30
```

```mistake
id: mis-approve-unread
concept: reviewing
wrong: Approving because the tests pass.
right: Approving because the diff was read and the tests pass.
why: Passing tests prove only what they test.
```

```exercise
id: ex-first-read
type: short-answer
level: basic
concept: reviewing
prompt: What do you read before the diff?
answer: the description
hint: It comes first on the page, above the diff.
solution: The description says what the diff is meant to do.
```

### <a id="2.1.1"></a>2.1.1 Verified state

What this section was last measured against:

```yaml
checked: 2026-11-30
suites: [unit, integration]
debt: absent   # never measured, which is not "none"
```

### <a id="2.1.2"></a>2.1.2 Severity scale

| Severity | Meaning |
|---|---|
| blocker | the change must not merge |
| minor | fix it in this change or the next |

A blocker is named first in [the verdict](#2.1.3).

### <a id="2.1.3"></a>2.1.3 Writing the verdict

Open with the verdict, then each finding with its severity from
[the severity scale](#2.1.2). The steps are in [section 2.1](#2.1).

### <a id="2.1.4"></a>2.1.4 Merging
<!-- audience: maintainer -->

A maintainer merges once the verdict approves.

## <a id="2.2"></a>2.2 After the review

What follows a review is outside the skill.
