# Security policy

## Reporting a vulnerability

**Report privately, through GitHub's security advisories:** open the repository's
**Security** tab and choose **Report a vulnerability**. Do not open a public
issue, pull request or discussion.

Please include:

- what is affected (package, command, file) and at which commit;
- how to reproduce it, using invented data only;
- what you think the impact is.

You will get an acknowledgement, and the fix is coordinated in the private
advisory before anything is disclosed.

## A leaked secret or name

If you find a credential, a token, personal data, or a name the repository must
not contain (see [`CONTRIBUTING.md`](CONTRIBUTING.md)), report it the same private
way. **Do not quote it in a public place to point it out**, because that
publishes it a second time.

## Scope

Everything in this repository: the Python packages under `apps/`, the plugins
under `plugins/`, the tools under `tools/`, and the git hooks under `.githooks/`. Vulnerabilities
in third-party services these tools talk to go to that vendor.

## Supported versions

Only the `main` branch is supported. There are no maintained release branches.
