# <a id="1"></a>1 Crecimiento

> **Capítulo 1.** Cómo crece el coste con la entrada, leído como lo leería una voz.

## <a id="1.1"></a>1.1 Órdenes de crecimiento

Un bucle sobre la entrada cuesta `O(n)`; tres bucles anidados cuestan `n^3`, y la
búsqueda binaria cuesta `Θ(log n)`. Con el potencial Φ = 2n - c la cota se cumple. Las
palabras están en [la sección 1.2](#1.2) y en <https://www.example.org/growth>.

- Un paso *constante* es **barato**.
- Un paso sobre `file#number` nombra un lugar que las reglas no saben decir.

1. Primero vienen los bucles.

| Coste | Nombre |
|---|---|
| `O(1)` | constante |
| `O(n^2)` | cuadrático |

```
d/dx x^3 = 3x^2
```

```python
def total(xs):
    return sum(xs)
```

```spoken
Una función total que devuelve la suma de su lista.
```

```python
print(total([1, 2]))
```

```exercise
id: ex-growth-choice
type: choice
level: beginner
concept: growth
prompt: ¿Qué coste crece más rápido?
options:
  - {id: a, text: "`O(n)`"}
  - {id: b, text: "`n^3`"}
answer: b
hint: Compara las potencias de n.
solution: Un cubo supera a una recta, pues `n^3 / n = n^2` crece.
```

## <a id="1.2"></a>1.2 Palabras

```exercise
id: ex-growth-short
type: fill-blank
level: advanced
concept: growth
prompt: Dos bucles anidados sobre n elementos cuestan ___.
answer: ["O(n^2)", "n^2"]
hint: Multiplica los dos bucles.
solution: n por n es `n^2`.
figure:
  kind: loop-grid
  rows: 3
```
