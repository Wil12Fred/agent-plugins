# <a id="1"></a>1 Basics

> What every reader of this course may know.

## <a id="1.1"></a>1.1 Signing in

A client signs in with the email the studio registered. When that fails, ask the
studio for help.

```definition
id: def-account
term: account
text: The email and password a client signs in with.
```

```exercise
id: ex-sign-in
type: choice
level: basic
concept: sign-in
prompt: What does a client sign in with?
options:
  - {id: a, text: "The registered email"}
  - {id: b, text: "A phone number"}
answer: a
hint: The studio registered it.
solution: The email the studio registered.
```

```exercise
id: ex-reset-for-client
audience: staff
type: short-answer
level: advanced
concept: sign-in
prompt: Which tool resets a client's password?
answer: the admin
hint: Staff use it every day.
solution: The admin, under the client's profile.
```

```spoken
Staff only: which tool resets a client's password.
```

## <a id="1.2"></a>1.2 Roles
<!-- audience: staff -->

A studio gives each of its people a role in the admin. Signing in is in
[section 1.1](#1.1).

```definition
id: def-role
term: role
text: What a member of a studio's staff may do in the admin.
```

### <a id="1.2.1"></a>1.2.1 Restrictions

<!-- audience: cs -->

A client whose country changed is restricted until customer success lifts it.

```exercise
id: ex-restriction
type: short-answer
level: advanced
concept: restrictions
prompt: Who lifts a restriction after a change of country?
answer: customer success
hint: Not the studio.
solution: Customer success, from the internal admin.
```

## <a id="1.3"></a>1.3 Settlements
<!-- audience: partner -->

Payments are settled every week.

```definition
id: def-settlement
term: settlement
text: The weekly transfer of a studio's payments.
```
