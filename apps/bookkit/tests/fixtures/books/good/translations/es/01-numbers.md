# <a id="1"></a>1 Números

## <a id="1.1"></a>1.1 Valor posicional

El valor de una cifra depende de su posición: en `352` el `5` vale cincuenta.
Ver [la sección 1.2](#1.2) y [el capítulo 2](02-fractions.md#2.1); `2 + 3
x 4` sigue en la línea siguiente.

```definition
id: def-place-value
term: valor posicional
text: El valor que tiene una cifra por su posición en un numeral.
```

### <a id="1.1.1"></a>1.1.1 Leer numerales

| Numeral | Se lee |
|---|---|
| `352` | trescientos cincuenta y dos |
| `1 \| 2` | una barra dentro de una celda |

```exercise
id: ex-place-value-choice
type: choice
level: beginner
concept: place-value
prompt: ¿Qué vale la cifra `5` en `352`?
options:
  - {id: a, text: "cinco"}
  - {id: b, text: "cincuenta"}
  - {id: c, text: "quinientos"}
answer: b
hint: Cuenta las posiciones desde la derecha.
solution: El `5` está en las decenas, así que vale 5 x 10 = 50.
```

## <a id="1.2"></a>1.2 Orden de las operaciones

La multiplicación va antes que la suma:

```python
print(2 + 3 * 4)
```

```theorem
id: thm-distributive
name: propiedad distributiva
statement: Para todos los números a, b y c, a(b + c) = ab + ac.
proof: |
  Cuenta de dos maneras las celdas de un rectángulo de ancho a y largo b + c.
```

```example
id: eg-order
problem: Calcula 2 + 3 x 4.
solution: Primero la multiplicación, 3 x 4 = 12, luego 2 + 12 = 14.
```

```mistake
id: mis-left-to-right
concept: order-of-operations
wrong: 2 + 3 x 4 = 20
right: 2 + 3 x 4 = 14
why: La multiplicación va antes que la suma.
```

```exercise
id: ex-order-multi
type: multi-choice
level: intermediate
concept: order-of-operations
prompt: ¿Qué expresiones valen 14?
options:
  - {id: a, text: "2 + 3 x 4"}
  - {id: b, text: "(2 + 3) x 4"}
  - {id: c, text: "2 x 7"}
answer: [a, c]
hint: Primero la multiplicación.
solution: (2 + 3) x 4 es 20; las otras dos valen 14.
```
