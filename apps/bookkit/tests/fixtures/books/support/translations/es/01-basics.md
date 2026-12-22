# <a id="1"></a>1 Lo básico

> Lo que todo lector de este curso puede saber.

## <a id="1.1"></a>1.1 Iniciar sesión

Un cliente inicia sesión con el correo que registró el estudio. Si falla, pide
ayuda al estudio.

```definition
id: def-account
term: cuenta
text: El correo y la contraseña con que un cliente inicia sesión.
```

```exercise
id: ex-sign-in
type: choice
level: basic
concept: sign-in
prompt: ¿Con qué inicia sesión un cliente?
options:
  - {id: a, text: "El correo registrado"}
  - {id: b, text: "Un número de teléfono"}
answer: a
hint: Lo registró el estudio.
solution: El correo que registró el estudio.
```

```exercise
id: ex-reset-for-client
audience: staff
type: short-answer
level: advanced
concept: sign-in
prompt: ¿Qué herramienta restablece la contraseña de un cliente?
answer: the admin
hint: El personal la usa a diario.
solution: El admin, en el perfil del cliente.
```

```spoken
Solo personal: qué herramienta restablece la contraseña de un cliente.
```

## <a id="1.2"></a>1.2 Roles
<!-- audience: staff -->

Un estudio da a cada persona un rol en el admin. Iniciar sesión está en
[la sección 1.1](#1.1).

```definition
id: def-role
term: rol
text: Lo que un miembro del personal puede hacer en el admin.
```

### <a id="1.2.1"></a>1.2.1 Restricciones

<!-- audience: cs -->

Un cliente que cambió de país queda restringido hasta que customer success lo levanta.

```exercise
id: ex-restriction
type: short-answer
level: advanced
concept: restrictions
prompt: ¿Quién levanta una restricción tras un cambio de país?
answer: customer success
hint: No el estudio.
solution: Customer success, desde el admin interno.
```

## <a id="1.3"></a>1.3 Liquidaciones
<!-- audience: partner -->

Los pagos se liquidan cada semana.

```definition
id: def-settlement
term: liquidación
text: La transferencia semanal de los pagos de un estudio.
```
