# Evidence template

One text file per run, beside the script that made it. Copy it; delete no heading: an empty one says
that nobody looked.

```markdown
# <what was tested>: <the rule in one line>

- Commit: <full id>, clean tree: yes/no
- Environment: <which, with versions; "local, disposable" if so>
- Started / ended: <with time zone>
- Command: `<exactly as run>`
- Output: <file, as text>

## Cases

Defined <n> · selected <n> · run <n> · passed <n> · failed <n> · skipped <n> · inconclusive <n>

| Case | Expected | Observed | Verdict | Note |
|---|---|---|---|---|

## Proof that it can fail

- What was broken: <one line of diff>
- Result with it broken: <cases that went red, and their message>
- Put back: <the diff is empty; passes again>

## Failures

| Case | Cause: code / expectation / infrastructure | Repeated? | What follows |
|---|---|---|---|

## Cleanup

`<query>` → 0, at <time>

Scratch files and processes: <removed, with the listing that shows it; or kept: path, size, why>

## Not checked

- <what a reader would assume and is not here, and why>
```

Rules `[ours]`:

- If two commits are compared, say what was compared. After a squash merge the same content has
  another id: an empty `git diff` between the two heads proves it, the ids do not.
- A number measured once is one observation. "The restart took 30 s" is true of that restart; a
  typical time needs several, and says how many.
- Failed runs stay. A folder that only holds the green one hides that there were five.
- Before committing the output, search it for tokens, keys, e-mail addresses and customers' data.
