## What this does

<!-- One feature. One or two sentences. If you wrote "and", consider two PRs. -->

## Why

<!-- The problem it solves. Link a public issue if there is one. -->

## Evidence

<!--
For each test you added: the rule it enforces, and what you mutated in the
code under test to watch it fail. "All tests pass" is a count, not evidence.
-->

| Test | Rule it enforces | Mutation that turned it red |
|---|---|---|
| | | |

## Checklist

- [ ] `make check` is green locally (lint, typecheck, test, validate, namegate)
- [ ] No company, product, customer, hostname, ticket key or person's account anywhere: code, docstrings, fixtures, defaults, paths, commit messages
- [ ] No credentials, tokens or personal data, not even expired ones and not even in fixtures
- [ ] Missing configuration **refuses** with an error naming the variable. Nothing guesses a default
- [ ] Every new test names its rule, has a control, and was **seen failing** against a mutated implementation
- [ ] One feature in this PR; commits follow `type(scope): subject`
- [ ] Any integration documents only public vendor behaviour; no vendor docs copied under partner terms
- [ ] READMEs updated if a package's contents or test counts changed
- [ ] Everything is in English

## Not covered

<!-- What this PR does not test or could not validate, and why. A gap you declare costs a sentence; one the reviewer finds costs the review. -->
