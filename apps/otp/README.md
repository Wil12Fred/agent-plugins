# otp

One-time codes (TOTP, RFC 6238) on this machine, from accounts kept in the OS keyring.

An authenticator app does not receive its codes, it computes them: the secret of the QR a service
showed once, and the time. Whoever holds the secret computes the same digits, so a code can be had
here without the phone, which no other app can read and whose screen would have to be unlocked.
`otp code` gives the digits of the moment and never the secret: a script or an agent can be given
codes without what makes them.

```bash
otp import --image export.png --confirm-prod-write   # an authenticator's export QR, every account
otp add me@example.org --confirm-prod-write < secret.txt   # one account: its secret or its otpauth:// link
otp list                                               # names, issuers, digits; never a secret
otp code example                                       # 123456  (17 s left)
otp --json code example --fresh 5                      # wait for the next one if this lasts under 5 s
otp remove example --confirm-prod-write
```

| Command | What it does |
|---|---|
| `list` | the accounts: name, issuer, digits, period |
| `code <name>` | the code and the seconds it lasts. `<name>`: whole, any case, or a part only one account has; a part two have is refused, not guessed. `--fresh N` waits for the next code when this one lasts fewer than N seconds |
| `add <name>` | one account, its secret or its `otpauth://totp/...` link **read from stdin** (typed without echo at a terminal): an argument is seen by every process of the machine. `--issuer`, `--digits`, `--period`, `--algorithm` are for a bare secret |
| `import` | every account in `otpauth-migration://` links (the QR an authenticator shows to move its accounts to another device, one or several) or `otpauth://` links, one per line on stdin; `--image` reads the QR codes of a picture with `zbarimg` |
| `remove <name>` | one account out of the keyring |

Every write takes `--dry-run` and refuses without `--confirm-prod-write`: the keyring is outside
any repository, so reverting a commit does not undo it. One already kept is left as it was unless
`--replace`.

## Where the secrets are

In the OS keyring, through `secret-tool` (libsecret): one item for each account, `service=otp
account=<name>`, its secret the account as a line of JSON. Never a file. `secret-tool search` writes
an item's attributes to stderr and only its label and secret to stdout (measured with libsecret
0.21), so the list is read from the secrets, which carry the name too.

What this does not protect: anything that runs as you can ask the keyring for an item, with
`secret-tool lookup` or by any other means, and a secret on this machine is no longer a second
factor kept apart from it. Keep here only the accounts that a program has to sign in to; where a
service offers a token or an account for programs, that is better than a person's second factor.

## What is left out

- **Counter-based accounts (HOTP).** Their counter moves on with each code; a copy here would fall
  out of step with the phone's. An import says which were left and why.
- **MD5**, which the export format has a number for and RFC 6238 does not name.

## Tests

23: the RFC 4226 and RFC 6238 vectors (all three hashes, a leading zero kept), and `oathtool` as
the control that is not this package when it is installed; both kinds of link, an export written
by hand from its schema, one cut short; the command against a keyring in memory, and the keyring
against `secret-tool` as it answered here, a secret never among its arguments.
