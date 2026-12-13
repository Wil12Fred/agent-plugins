## Specs

- A change bigger than a small fix starts with a spec in `specs/<folder>/spec.md`, from
  `specs/_templates/`. A bug needs only its reproduction, its criterion and its regression test.
- The spec opens with a `Status:` and names the rules of <this file | the constitution> it
  touches. An exception to a rule is justified there, before any code.
- Acceptance criteria come from whoever asked. Proposed ones are marked as proposed.
- Each criterion ends with its test and its evidence. "None" is allowed; a blank is not.
- When the work lands, the same change <moves what is still useful to the README or `docs/` and
  deletes the spec | sets its status to done and leaves it as a dated record>.
