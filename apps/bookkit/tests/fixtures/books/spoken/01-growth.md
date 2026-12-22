# <a id="1"></a>1 Growth

> **Chapter 1.** How cost grows with the input, read as a voice would read it.

## <a id="1.1"></a>1.1 Orders of growth

A loop over the input costs `O(n)`; three nested loops cost `n^3`, and binary
search costs `Θ(log n)`. With the potential Φ = 2n - c the bound holds. The
words are in [section 1.2](#1.2) and at <https://www.example.org/growth>.

- A *constant* step is **cheap**.
- A step over `file#number` names a place the rules cannot say.

1. First come the loops.

| Cost | Name |
|---|---|
| `O(1)` | constant |
| `O(n^2)` | quadratic |

```
d/dx x^3 = 3x^2
```

```python
def total(xs):
    return sum(xs)
```

```spoken
A function total that returns the sum of its list.
```

```python
print(total([1, 2]))
```

```exercise
id: ex-growth-choice
type: choice
level: beginner
concept: growth
prompt: Which cost grows fastest?
options:
  - {id: a, text: "`O(n)`"}
  - {id: b, text: "`n^3`"}
answer: b
hint: Compare the powers of n.
solution: A cube outgrows a line, since `n^3 / n = n^2` grows.
```

## <a id="1.2"></a>1.2 Words

```exercise
id: ex-growth-short
type: fill-blank
level: advanced
concept: growth
prompt: Two nested loops over n items cost ___.
answer: ["O(n^2)", "n^2"]
hint: Multiply the two loops.
solution: n times n is `n^2`.
figure:
  kind: loop-grid
  rows: 3
```
