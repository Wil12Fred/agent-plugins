# <a id="1"></a>1 Numbers

> **Chapter 1.** Place value and the order of operations, with one example of
> each kind of typed block a book may carry.

## <a id="1.1"></a>1.1 Place value

A digit's value depends on its place: in `352` the `5` stands for fifty. The
order of operations is in [section 1.2](#1.2), and fractions in
[chapter 2](02-fractions.md#2.1). A code span may continue on the next line of
its paragraph, as `2 + 3
x 4` does here.

```definition
id: def-place-value
term: place value
text: |
  The value a digit has because of its position in a numeral.
```

### <a id="1.1.1"></a>1.1.1 Reading numerals

| Numeral | Read as |
|---|---|
| `352` | three hundred and fifty-two |
| `1 \| 2` | a pipe written inside a cell |

```exercise
id: ex-place-value-choice
type: choice
level: beginner
concept: place-value
prompt: |
  What does the digit `5` stand for in `352`?
options:
  - {id: a, text: "five"}
  - {id: b, text: "fifty"}
  - {id: c, text: "five hundred"}
answer: b
hint: Count the places from the right.
solution: |
  The `5` is in the tens place, so it stands for 5 x 10 = 50.
```

## <a id="1.2"></a>1.2 Order of operations

Multiplication comes before addition:

```python
print(2 + 3 * 4)
```

```theorem
id: thm-distributive
name: distributive law
statement: For all numbers a, b and c, a(b + c) = ab + ac.
proof: |
  Count the cells of a rectangle a wide and b + c long in two ways.
```

```example
id: eg-order
problem: Evaluate 2 + 3 x 4.
solution: Multiplication first, 3 x 4 = 12, then 2 + 12 = 14.
```

```mistake
id: mis-left-to-right
concept: order-of-operations
wrong: 2 + 3 x 4 = 20
right: 2 + 3 x 4 = 14
why: Multiplication is done before addition, whatever the reading order.
```

```exercise
id: ex-order-multi
type: multi-choice
level: intermediate
concept: order-of-operations
prompt: |
  Which expressions equal 14? The first one, in code:

      print(2 + 3 * 4)
options:
  - {id: a, text: "2 + 3 x 4"}
  - {id: b, text: "(2 + 3) x 4"}
  - {id: c, text: "2 x 7"}
answer: [a, c]
hint: Do the multiplication first.
solution: (2 + 3) x 4 is 20; the other two are 14.
```
