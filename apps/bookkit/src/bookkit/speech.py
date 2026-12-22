"""Saying a formula in words: the rules a book's spoken text falls back on.

A book writes its math as text (``O(n log n)``, ``x^(p - 1)``, ``Φ(D_i) ≥ 0``), in code spans
or in prose. :func:`say` reads one such formula in English or Spanish, deterministically:
``O(n)`` is "big O of n", ``n^3`` "n cubed", ``Θ(log n)`` "theta of log n", never "O
parenthesis n". What it cannot read with confidence (a parse it does not finish, a symbol it
does not know, a file name, a string) it still reads as best it can, and says so, so that a
writer can give that text its words in the book's spoken map.

:func:`say_prose` finds the formulas in a run of prose (``Φ = 2n - c``, ``α ≤ 1``, ``x^p``,
``O(1)``) and reads each, leaving the words around them as they are.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

LANGS = ("en", "es")
"""The languages the rules speak. Any other language reads every formula as unsaid."""


@dataclass(frozen=True)
class Said:
    """A formula read aloud, and whether the rules are sure of the reading."""

    text: str
    confident: bool
    reason: str = ""


class _Unsaid(Exception):
    """The rules cannot read this formula with confidence."""


# --- words -------------------------------------------------------------------------------

GREEK = {
    "α": "alpha",
    "β": "beta",
    "γ": "gamma",
    "δ": "delta",
    "ε": "epsilon",
    "ϵ": "epsilon",
    "ζ": "zeta",
    "η": "eta",
    "θ": "theta",
    "ι": "iota",
    "κ": "kappa",
    "λ": "lambda",
    "μ": "mu",
    "ν": "nu",
    "ξ": "xi",
    "π": "pi",
    "ρ": "rho",
    "σ": "sigma",
    "τ": "tau",
    "υ": "upsilon",
    "φ": "phi",
    "ϕ": "phi",
    "χ": "chi",
    "ψ": "psi",
    "ω": "omega",
    "Γ": "gamma",
    "Δ": "delta",
    "Θ": "theta",
    "Λ": "lambda",
    "Ξ": "xi",
    "Π": "pi",
    "Σ": "sigma",
    "Φ": "phi",
    "Ψ": "psi",
    "Ω": "omega",
}
GREEK_ES = {
    "alpha": "alfa",
    "epsilon": "épsilon",
    "lambda": "lambda",
    "mu": "mi",
    "nu": "ni",
    "xi": "xi",
    "upsilon": "ípsilon",
    "phi": "fi",
    "chi": "ji",
    "psi": "psi",
    "rho": "ro",
}
GREEK_NAMES = frozenset(GREEK.values()) | {"Theta", "Omega", "Phi", "Delta", "Sigma", "Lambda"}

SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱ", "0123456789+-ni")
SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉ᵢⱼₙₖ", "0123456789ijnk")

FILE_NAME = re.compile(r"\.(md|py|json|toml|txt|html|xhtml|epub|yaml|yml|c|h|js|ts|css)$")

# Each word table: (English, Spanish).
_W: dict[str, tuple[str, str]] = {
    # relations: the verb form, used between two sides
    "=": ("equals", "es igual a"),
    "==": ("equals", "es igual a"),
    "<": ("is less than", "es menor que"),
    ">": ("is greater than", "es mayor que"),
    "<=": ("is less than or equal to", "es menor o igual que"),
    ">=": ("is greater than or equal to", "es mayor o igual que"),
    "!=": ("is not equal to", "es distinto de"),
    "≈": ("is approximately", "es aproximadamente"),
    "->": ("tends to", "tiende a"),
    "=>": ("implies", "implica"),
    "<=>": ("if and only if", "si y solo si"),
    "∈": ("is in", "pertenece a"),
    "∉": ("is not in", "no pertenece a"),
    ":=": ("is defined as", "se define como"),
    "+=": ("is increased by", "se incrementa en"),
    "-=": ("is decreased by", "se reduce en"),
    "*=": ("is multiplied by", "se multiplica por"),
    "<<": ("is much less than", "es mucho menor que"),
    ">>": ("is much greater than", "es mucho mayor que"),
    "|->": ("maps to", "se asigna a"),
    "=/=>": ("does not imply", "no implica"),
    "->+": ("tends from the right to", "tiende por la derecha a"),
    "->-": ("tends from the left to", "tiende por la izquierda a"),
    "/=": ("is divided by", "se divide entre"),
    # arithmetic
    "+": ("plus", "más"),
    "-": ("minus", "menos"),
    "±": ("plus or minus", "más o menos"),
    "*": ("times", "por"),
    "/": ("over", "entre"),
    "÷": ("divided by", "dividido entre"),
    "//": ("integer-divided by", "en división entera entre"),
    "%": ("mod", "módulo"),
    "mod": ("mod", "módulo"),
    "&": ("bitwise and", "y bit a bit"),
    ".": ("dot", "punto"),
    "maps": ("{f} maps {a} to {b}", "{f} va de {a} a {b}"),
    "such-that": ("the set of {a} such that {b}", "el conjunto de {a} tales que {b}"),
    "dunder": ("dunder {name}", "dunder {name}"),
    "underscore": ("underscore {name}", "guion bajo {name}"),
    "star": ("star", "estrella"),
    # pieces
    "squared": ("squared", "al cuadrado"),
    "cubed": ("cubed", "al cubo"),
    "power": ("to the power", "elevado a"),
    "transpose": ("transpose", "traspuesta"),
    "sub": ("sub", "subíndice"),
    "prime1": ("prime", "prima"),
    "prime2": ("double prime", "segunda"),
    "prime3": ("triple prime", "tercera"),
    "factorial": ("factorial", "factorial"),
    "quantity": ("the quantity", "la cantidad"),
    "of": ("of", "de"),
    "at": ("at", "en"),
    "dot": ("dot", "punto"),
    "infinity": ("infinity", "infinito"),
    "etc": ("and so on", "etcétera"),
    "upto": ("and so on up to", "y así hasta"),
    "pair": ("the pair", "el par"),
    "tuple": ("the tuple", "la tupla"),
    "list": ("the list", "la lista"),
    "empty-list": ("the empty list", "la lista vacía"),
    "set": ("the set", "el conjunto"),
    "empty-set": ("the empty set", "el conjunto vacío"),
    "matrix": ("the matrix with rows", "la matriz de filas"),
    "and": ("and", "y"),
    "interval": ("the interval from {a} to {b}", "el intervalo de {a} a {b}"),
    "included": ("included", "incluido"),
    "excluded": ("excluded", "excluido"),
    "abs": ("the absolute value of", "el valor absoluto de"),
    "size": ("the size of", "el tamaño de"),
    "norm": ("the norm of", "la norma de"),
    "times10": ("times 10 to the power", "por 10 elevado a"),
    "partial": ("partial", "parcial"),
    "deriv-wrt": ("the derivative with respect to {x} of", "la derivada respecto de {x} de"),
    "deriv-alone": ("the derivative with respect to {x}", "la derivada respecto de {x}"),
    "deriv-of": ("the derivative of {f} with respect to {x}", "la derivada de {f} respecto de {x}"),
    "pderiv-wrt": (
        "the partial derivative with respect to {x} of",
        "la derivada parcial respecto de {x} de",
    ),
    "pderiv-alone": (
        "the partial derivative with respect to {x}",
        "la derivada parcial respecto de {x}",
    ),
    "pderiv-of": (
        "the partial derivative of {f} with respect to {x}",
        "la derivada parcial de {f} respecto de {x}",
    ),
    "log-base": ("log base {b}", "logaritmo en base {b}"),
}

BARE: dict[str, tuple[str, str]] = {
    "=": ("equals", "igual a"),
    "==": ("equals", "igual a"),
    "<": ("less than", "menor que"),
    ">": ("greater than", "mayor que"),
    "<=": ("less than or equal to", "menor o igual que"),
    ">=": ("greater than or equal to", "mayor o igual que"),
    "!=": ("not equal to", "distinto de"),
    "≈": ("approximately", "aproximadamente"),
}
"""A relation with nothing on its left (``>= 0``): what it is, not what something is."""

LONE: dict[str, tuple[str, str]] = {
    "->": ("leads to", "lleva a"),
    "=>": ("implies", "implica"),
    "/": ("divided by", "dividido entre"),
    "≈": ("approximately", "aproximadamente"),
}
"""An operator written alone (`` `->` ``, a lone ``→`` in prose): what it says."""

ONE_SIDED = re.compile(r"->\s*([^\s{}(),+-]+)([+-])(?=\s*(?:$|[},)]))")
"""``x->a+``: x tends to a from the right."""

FRACTIONS: dict[tuple[str, str], tuple[str, str]] = {
    ("1", "2"): ("one half", "un medio"),
    ("1", "3"): ("one third", "un tercio"),
    ("2", "3"): ("two thirds", "dos tercios"),
    ("1", "4"): ("one quarter", "un cuarto"),
    ("3", "4"): ("three quarters", "tres cuartos"),
}

FUNCTIONS: dict[str, tuple[str, str]] = {
    "O": ("big O of", "O grande de"),
    "o": ("little o of", "o pequeña de"),
    "Θ": ("theta of", "theta de"),
    "Theta": ("theta of", "theta de"),
    "Ω": ("big omega of", "omega grande de"),
    "Omega": ("big omega of", "omega grande de"),
    "sqrt": ("the square root of", "la raíz cuadrada de"),
    "√": ("the square root of", "la raíz cuadrada de"),
    "cbrt": ("the cube root of", "la raíz cúbica de"),
    "abs": ("the absolute value of", "el valor absoluto de"),
    "exp": ("e to the power", "e elevado a"),
    "ln": ("the natural log of", "el logaritmo natural de"),
    "log": ("the log of", "el logaritmo de"),
    "log2": ("log base 2 of", "el logaritmo en base 2 de"),
    "lg": ("log base 2 of", "el logaritmo en base 2 de"),
    "log10": ("log base 10 of", "el logaritmo en base 10 de"),
    "sin": ("the sine of", "el seno de"),
    "cos": ("the cosine of", "el coseno de"),
    "tan": ("the tangent of", "la tangente de"),
    "tanh": ("the hyperbolic tangent of", "la tangente hiperbólica de"),
    "sinh": ("the hyperbolic sine of", "el seno hiperbólico de"),
    "cosh": ("the hyperbolic cosine of", "el coseno hiperbólico de"),
    "arctan": ("the arctangent of", "el arcotangente de"),
    "max": ("the maximum of", "el máximo de"),
    "min": ("the minimum of", "el mínimo de"),
    "floor": ("the floor of", "el piso de"),
    "ceil": ("the ceiling of", "el techo de"),
    "len": ("the length of", "la longitud de"),
    "det": ("the determinant of", "el determinante de"),
    "grad": ("the gradient of", "el gradiente de"),
    "∇": ("the gradient of", "el gradiente de"),
}
"""Functions with a reading of their own, applied with parentheses or before an operand."""

PREFIX = {
    "log": ("log", "log de"),
    "ln": ("ln", "logaritmo natural de"),
    "log2": ("log base 2 of", "logaritmo en base 2 de"),
    "lg": ("log base 2 of", "logaritmo en base 2 de"),
    "log10": ("log base 10 of", "logaritmo en base 10 de"),
    "sin": ("sine of", "seno de"),
    "cos": ("cosine of", "coseno de"),
    "tan": ("tangent of", "tangente de"),
    "tanh": ("tanh of", "tangente hiperbólica de"),
    "exp": ("e to the power", "e elevado a"),
    "sqrt": ("the square root of", "la raíz cuadrada de"),
    "√": ("the square root of", "la raíz cuadrada de"),
    "grad": ("the gradient of", "el gradiente de"),
    "∇": ("the gradient of", "el gradiente de"),
    "det": ("the determinant of", "el determinante de"),
}
"""Functions written before their operand without parentheses: ``log n``, ``grad f``.
``n log n`` stays "n log n", as it is said."""

BIG = {
    "sum": ("the sum", "la suma"),
    "∑": ("the sum", "la suma"),
    "Σ": ("the sum", "la suma"),
    "prod": ("the product", "el producto"),
    "∏": ("the product", "el producto"),
    "integral": ("the integral", "la integral"),
    "int": ("the integral", "la integral"),
    "∫": ("the integral", "la integral"),
    "lim": ("the limit", "el límite"),
    "max": ("the maximum", "el máximo"),
    "min": ("the minimum", "el mínimo"),
    "argmax": ("the argmax", "el argmax"),
    "argmin": ("the argmin", "el argmin"),
}
"""Operators that take everything after them up to a relation: ``sum_{i=1}^{n} a_i``."""

NAMES: dict[str, tuple[str, str]] = {
    "inf": ("infinity", "infinito"),
    "infinity": ("infinity", "infinito"),
    "∞": ("infinity", "infinito"),
    "O": ("big O", "O grande"),
    "Θ": ("theta", "theta"),
    "Ω": ("big omega", "omega grande"),
    "sqrt": ("square root", "raíz cuadrada"),
    "∅": ("the empty set", "el conjunto vacío"),
}
"""Names with a reading of their own when they stand alone."""

RELATIONS = frozenset(
    {"=", "==", "<", ">", "<=", ">=", "!=", "≈", "->", "=>", "<=>", "∈", "∉", ":=", "+=", "-="}
    | {"*=", "/=", "<<", ">>", "|->", "=/=>", "->+", "->-"}
)
ADDITIVE = frozenset({"+", "-", "±"})
MULTIPLICATIVE = frozenset({"*", "/", "÷", "//", "%", "mod", "&", "."})
WORD_SUBSCRIPTS = frozenset(
    {"hat", "bar", "tilde", "star", "new", "old", "min", "max", "prev", "next", "opt"}
)

WORD_SUBSCRIPTS_ES = {"hat": "sombrero", "bar": "barra", "star": "estrella", "tilde": "tilde"}

# Unicode operators written as their ASCII counterparts.
_ALIASES = {
    "≤": "<=",
    "≥": ">=",
    "≠": "!=",
    "→": "->",
    "⇒": "=>",
    "⟹": "=>",
    "⇔": "<=>",
    "⟺": "<=>",
    "−": "-",
    "–": "-",
    "×": "*",
    "·": "*",
    "⋅": "*",
    "∗": "*",
    "…": "...",
    "**": "^",
    "≡": "==",
    "~": "≈",
    "+-": "±",
    "↦": "|->",
    "≪": "<<",
    "≫": ">>",
}

_OPERATORS = sorted(
    [
        "<=>",
        "...",
        "<=",
        ">=",
        "!=",
        "==",
        "->",
        "=>",
        ":=",
        "+=",
        "-=",
        "*=",
        "/=",
        "//",
        "=/=>",
        "|->",
        "->+",
        "->-",
        "<<",
        ">>",
        "+-",
        ".",
        ":",
        "&",
        "**",
        "||",
        *"+-*/^=<>()[]{},|!_'%;",
        *_ALIASES,
        "±",
        "÷",
        "≈",
        "∈",
        "∉",
        "∞",
        "√",
        "∑",
        "∏",
        "∫",
        "∇",
        "∅",
    ],
    key=len,
    reverse=True,
)


def word(key: str, lang: str) -> str:
    en, es = _W[key]
    return es if lang == "es" else en


def _pick(pair: tuple[str, str], lang: str) -> str:
    return pair[1] if lang == "es" else pair[0]


# --- tokens ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tok:
    kind: str
    """``num``, ``name``, ``op``, ``sup`` (a Unicode superscript), ``sub``, ``end``."""
    text: str
    spaced: bool
    """Whether whitespace comes before it: ``f(x)`` is a call, ``f (x)`` a product."""


NUMBER = re.compile(r"\d+(?:_\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?")
HYPHENATED = re.compile(r"[A-Za-z]{2,}(?:-[A-Za-z]{2,})+")
DOTTED = re.compile(r"[^\W\d][\w]*(?:\.[^\W\d][\w]*)+")
NAME = re.compile(r"∂?[^\W\d_][^\W_]*")
SUP_RUN = re.compile("[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱ]+")
SUB_RUN = re.compile("[₀₁₂₃₄₅₆₇₈₉ᵢⱼₙₖ]+")


def tokens(text: str) -> list[Tok]:
    found: list[Tok] = []
    i = 0
    spaced = False
    while i < len(text):
        c = text[i]
        if c.isspace():
            spaced = True
            i += 1
            continue
        if c == "_" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in ")]}'")):
            under = re.compile(r"_+[A-Za-z0-9]\w*").match(text, i)
            if under:
                found.append(Tok("name", under.group(0), spaced))
                spaced = False
                i = under.end()
                continue
        m = (
            SUP_RUN.match(text, i)
            or SUB_RUN.match(text, i)
            or NUMBER.match(text, i)
            or HYPHENATED.match(text, i)
            or DOTTED.match(text, i)
        )
        kind = ""
        if m and m.re is SUP_RUN:
            kind, value = "sup", m.group(0).translate(SUPERSCRIPTS)
        elif m and m.re is SUB_RUN:
            kind, value = "sub", m.group(0).translate(SUBSCRIPTS)
        elif m and m.re is NUMBER:
            kind, value = "num", m.group(0)
        elif m:
            kind, value = "name", m.group(0)
        else:
            m = NAME.match(text, i)
            if m:
                kind, value = "name", m.group(0)
            else:
                op = next((o for o in _OPERATORS if text.startswith(o, i)), "")
                if not op:
                    raise _Unsaid(f"no rule for {c!r}")
                found.append(Tok("op", _ALIASES.get(op, op), spaced))
                spaced = False
                i += len(op)
                continue
        found.append(Tok(kind, value, spaced))
        spaced = False
        i = m.end()
    found.append(Tok("end", "", spaced))
    return found


# --- the tree ----------------------------------------------------------------------------


@dataclass
class Node:
    kind: str
    text: str = ""
    kids: list[Node] = field(default_factory=list)
    ops: list[str] = field(default_factory=list)

    @property
    def compound(self) -> bool:
        """Whether reading it aloud needs a boundary when something follows: a sum, a
        product with an explicit operator, a relation, a signed term."""
        if self.kind == "group":
            return self.kids[0].compound
        if self.kind in ("add", "rel", "neg", "big", "seq"):
            return True
        if self.kind == "mul":
            if self.ops == ["/"] and all(k.kind == "num" for k in self.kids):
                return False  # 1/2
            return any(op != "" for op in self.ops) or any(k.compound for k in self.kids)
        return False


ATOM_START = frozenset({"(", "[", "{", "|", "||", "√", "∞", "∑", "∏", "∫", "∇", "∅", "..."})


class _Parser:
    def __init__(self, toks: list[Tok], partial: bool) -> None:
        self.toks = toks
        self.i = 0
        self.abs_depth = 0
        self.partial = partial

    @property
    def tok(self) -> Tok:
        return self.toks[self.i]

    def take(self) -> Tok:
        t = self.toks[self.i]
        self.i += 1
        return t

    def is_op(self, *ops: str) -> bool:
        return self.tok.kind == "op" and self.tok.text in ops

    def expect(self, *ops: str) -> str:
        if not self.is_op(*ops):
            raise _Unsaid(f"expected {' or '.join(ops)}")
        return self.take().text

    def starts_atom(self) -> bool:
        t = self.tok
        if t.kind in ("num", "name"):
            return True
        if t.kind != "op" or t.text not in ATOM_START:
            return False
        return not (t.text in ("|", "||") and self.abs_depth)

    def parse(self) -> Node:
        node = self.seq()
        if self.tok.kind != "end":
            raise _Unsaid(f"no rule for what follows at {self.tok.text!r}")
        return node

    def seq(self) -> Node:
        items = [self.rel()]
        seps: list[str] = []
        while self.is_op(",", ";", ":"):
            sep = self.take().text
            if self.tok.kind == "end" or self.is_op(")", "]", "}"):
                if sep == ":":
                    seps.append(sep)
                    items.append(Node("none"))
                break  # a trailing comma: (x,)
            seps.append(sep)
            items.append(self.rel())
        return items[0] if len(items) == 1 else Node("seq", kids=items, ops=seps)

    def rel(self) -> Node:
        ops: list[str] = []
        kids: list[Node] = []
        if self.i == 0 and self.tok.kind == "op" and self.tok.text in RELATIONS:
            ops.append(self.take().text)  # ">= 0" on its own
            kids.append(Node("none"))
        kids.append(self.add())
        while self.tok.kind == "op" and self.tok.text in RELATIONS:
            ops.append(self.take().text)
            if self.partial and self.tok.kind == "end":
                kids.append(Node("none"))
                break
            kids.append(self.add())
        return kids[0] if not ops else Node("rel", kids=kids, ops=ops)

    def add(self) -> Node:
        kids = [self.mul()]
        ops: list[str] = []
        while self.tok.kind == "op" and self.tok.text in ADDITIVE:
            ops.append(self.take().text)
            kids.append(self.mul())
        return kids[0] if not ops else Node("add", kids=kids, ops=ops)

    def mul(self) -> Node:
        kids = [self.unary()]
        ops: list[str] = []
        while True:
            if self.tok.kind == "name" and self.tok.text == "mod":
                self.take()
                ops.append("mod")
                kids.append(self.unary())
            elif self.tok.kind == "op" and self.tok.text in MULTIPLICATIVE:
                op = self.take().text
                right = self.unary()
                left = kids[-1]
                if op == "/" and _differential(left, right):
                    kids[-1] = self._derivative(left, right)
                    continue
                ops.append(op)
                kids.append(right)
            elif self.starts_atom():
                ops.append("")
                kids.append(self.unary())
            else:
                break
        return kids[0] if not ops else Node("mul", kids=kids, ops=ops)

    def _derivative(self, top: Node, bottom: Node) -> Node:
        partial = top.text.startswith("∂")
        var = Node("name", bottom.text[1:])
        what = top.text[1:]
        if what:  # dL/dv
            return Node("deriv", "partial" if partial else "", [Node("name", what), var])
        if self.starts_atom():  # d/dx f
            return Node("deriv", "partial" if partial else "", [Node("none"), var, self.mul()])
        return Node("deriv", "partial" if partial else "", [Node("none"), var])

    def unary(self) -> Node:
        if self.tok.kind == "op" and self.tok.text in ADDITIVE:
            op = self.take().text
            return Node("neg", op, [self.unary()])
        t = self.tok
        name = t.text if t.kind in ("name", "op") else ""
        if name in BIG and not (self.toks[self.i + 1].text == "(" and name in ("max", "min")):
            nxt = self.toks[self.i + 1]
            if nxt.kind != "end" and not (nxt.kind == "op" and nxt.text in RELATIONS | {",", ")"}):
                return self.big()
        if t.kind == "name" and t.text in PREFIX:
            self.take()
            fn = Node("name", t.text)
            if self.is_op("_") and not self.tok.spaced:
                self.take()
                fn = Node("sub", kids=[fn, self.sub_atom()])
            if self.starts_atom() and self.tok.spaced:  # log n, log_2 n, grad f
                return Node("app", kids=[fn, self.power()])
            return self._postfix_power(fn)  # log(n), or log alone
        return self.power()

    def big(self) -> Node:
        name = self.take().text
        sub = sup = Node("none")
        if self.is_op("_"):
            self.take()
            sub = self.sub_atom()
        if self.is_op("^"):
            self.take()
            sup = self.sub_atom()
        if self.tok.kind == "end" or (self.tok.kind == "op" and self.tok.text in RELATIONS):
            if sub.kind == "none":
                raise _Unsaid(f"{name} with nothing after it")
            return Node("big", name, [sub, sup, Node("none")])  # lim_{x->a+} alone
        return Node("big", name, [sub, sup, self.add()])

    def sub_atom(self) -> Node:
        """What follows ``_`` or a big operator's ``^``: a braced expression or one atom."""
        if self.is_op("{"):
            self.take()
            inner = self.seq()
            self.expect("}")
            return inner
        if self.is_op("("):
            return self.atom()
        if self.is_op("-", "+"):
            op = self.take().text
            return Node("neg", op, [self.sub_atom()])
        t = self.take()
        if t.kind in ("num", "name"):
            return Node(t.kind, t.text)
        if t.kind == "op" and t.text == "∞":
            return Node("name", "∞")
        raise _Unsaid(f"no rule for a subscript {t.text!r}")

    def power(self) -> Node:
        return self._postfix_power(self.atom())

    def _postfix_power(self, base: Node) -> Node:
        base = self.postfix(base)
        if self.is_op("^"):
            self.take()
            if self.is_op("-", "+"):
                op = self.take().text
                exponent = Node("neg", op, [self.postfix(self.atom())])
            elif self.is_op("{"):
                exponent = self.sub_atom()
            else:
                exponent = self.postfix(self.atom())
            base = Node("pow", kids=[base, exponent])
            if self.is_op("^"):
                raise _Unsaid("a power of a power")
        return base

    def postfix(self, node: Node) -> Node:
        while True:
            t = self.tok
            if t.kind == "sup":
                self.take()
                node = Node("pow", kids=[node, _num_or_name(t.text)])
            elif t.kind == "sub":
                self.take()
                node = Node("sub", kids=[node, _num_or_name(t.text)])
            elif t.kind != "op" or t.spaced:
                return node
            elif t.text == "_":
                self.take()
                node = Node("sub", kids=[node, self.sub_atom()])
            elif t.text == "'" and _primable(node):
                count = 0
                while self.is_op("'") and not (count and self.tok.spaced):
                    self.take()
                    count += 1
                node = Node("prime", str(count), [node])
            elif t.text == "*" and self._star():
                self.take()
                node = Node("sub", kids=[node, Node("name", "star")])
            elif t.text == "!":
                self.take()
                node = Node("fact", kids=[node])
            elif t.text == "(" and _product(node, self.toks, self.i):
                return node  # n(n + 1): a product, read by mul
            elif t.text == "(" and node.kind in ("name", "sub", "prime", "call", "index"):
                self.take()
                args = [] if self.is_op(")") else _items(self.seq())
                self.expect(")")
                node = Node("call", kids=[node, *args])
            elif t.text == "[" and node.kind in ("name", "sub", "index", "call"):
                self.take()
                args = _items(self.seq())
                self.expect("]")
                node = Node("index", kids=[node, *args])
            else:
                return node

    def _star(self) -> bool:
        """``w*``, the optimum: a star with nothing to multiply after it."""
        after = self.toks[self.i + 1]
        if after.kind in ("num", "name") and not after.spaced:
            return False
        if after.kind == "end" or after.spaced:
            return after.kind == "end" or (after.kind == "op" and after.text in RELATIONS)
        return after.kind == "op" and after.text in (")", "]", ",", "}", "/")

    def atom(self) -> Node:
        t = self.take()
        if t.kind == "num":
            return Node("num", t.text)
        if t.kind == "name":
            return Node("name", t.text)
        if t.kind != "op":
            raise _Unsaid("a formula that ends too soon")
        if t.text in ("(", "["):
            if self.is_op(")", "]"):
                close = self.take().text
                return Node("list", t.text + close)
            inner = self.seq()
            close = self.expect(")", "]")
            items = _items(inner)
            if t.text == "(" and close == ")" and len(items) == 1:
                return Node("group", kids=items)
            return Node("list", t.text + close, items)
        if t.text == "{":
            if self.is_op("}"):
                self.take()
                return Node("set")
            inner = self.seq()
            self.expect("}")
            kids = inner.kids if inner.kind == "seq" else [inner]
            return Node("set", kids=kids, ops=inner.ops if inner.kind == "seq" else [])
        if t.text in ("|", "||"):
            self.abs_depth += 1
            inner = self.add()
            self.abs_depth -= 1
            self.expect(t.text)
            return Node("abs" if t.text == "|" else "norm", kids=[inner])
        if t.text in ("∞", "∅"):
            return Node("name", t.text)
        if t.text == "...":
            return Node("etc")
        if t.text in ("√", "∇"):
            return Node("app", kids=[Node("name", t.text), self.power()])
        raise _Unsaid(f"no rule for {t.text!r} here")


FACTORS = frozenset("abcijkmnx")
"""Letters that multiply a bracket rather than name a function: ``n(n + 1)``, ``x(1 - x)``;
``f(x)``, ``p(x + 1)`` and ``T(n)`` stay calls."""


def _product(node: Node, toks: list[Tok], i: int) -> bool:
    """Whether the bracket at ``i`` multiplies ``node``: a factor letter before a bracket
    that holds a sum or a difference."""
    if node.kind != "name" or node.text not in FACTORS:
        return False
    depth = 0
    for tok in toks[i:]:
        if tok.kind == "op" and tok.text in ("(", "["):
            depth += 1
        elif tok.kind == "op" and tok.text in (")", "]"):
            depth -= 1
            if depth == 0:
                return False
        elif depth == 1 and tok.kind == "op" and tok.text in ADDITIVE:
            return True
    return False


def _num_or_name(text: str) -> Node:
    return Node("num" if text.isdigit() else "name", text)


def _items(node: Node) -> list[Node]:
    if node.kind == "seq" and ":" in node.ops:
        raise _Unsaid("a colon inside brackets: a slice or a set")
    return node.kids if node.kind == "seq" else [node]


def _maps(node: Node) -> bool:
    """``A -> B`` after ``f:``: f maps A to B."""
    return node.kind == "rel" and node.ops == ["->"]


def _primable(node: Node) -> bool:
    """``f'``, ``ReLU'``, ``g(x)'`` are primes; a quote anywhere else opens a string."""
    return node.kind in ("name", "sub", "call", "group", "prime")


def _differential(top: Node, bottom: Node) -> bool:
    """``d/dx``, ``dL/dv``, ``∂f/∂x``: a derivative, not a quotient."""
    if top.kind != "name" or bottom.kind != "name":
        return False
    d = top.text[:1]
    return (
        d in ("d", "∂")
        and bottom.text[:1] == d
        and _is_variable(bottom.text[1:])
        and (len(top.text) == 1 or _is_variable(top.text[1:]))
    )


def _is_variable(text: str) -> bool:
    return len(text) == 1 or text in GREEK_NAMES or text in GREEK


# --- reading the tree --------------------------------------------------------------------


class _Speaker:
    def __init__(self, lang: str) -> None:
        self.lang = lang

    def w(self, key: str) -> str:
        return word(key, self.lang)

    def __call__(self, node: Node) -> str:
        method: Callable[[Node], str] = getattr(self, f"_{node.kind}")
        return method(node)

    def factor(self, node: Node) -> str:
        """A part read before something else: a compound one is "the quantity ...,"."""
        if node.kind == "group" and node.kids[0].compound:
            return f"{self.w('quantity')} {self(node.kids[0])},"
        return self(node)

    def tail(self, node: Node) -> str:
        """A part read last in its construct: a compound one closes with a comma."""
        said = self(node.kids[0]) if node.kind == "group" else self(node)
        return f"{said}," if node.compound else said

    def _none(self, node: Node) -> str:
        return ""

    def _num(self, node: Node) -> str:
        text = node.text.replace("_", "")
        m = re.fullmatch(r"([\d.]+)[eE]([-+]?)(\d+)", text)
        if m:
            sign = f"{self.w('-')} " if m.group(2) == "-" else ""
            return f"{m.group(1)} {self.w('times10')} {sign}{int(m.group(3))}"
        return text

    def _name(self, node: Node) -> str:
        return speak_name(node.text, self.lang)

    def _etc(self, node: Node) -> str:
        return self.w("etc")

    def _group(self, node: Node) -> str:
        return self(node.kids[0])

    def _seq(self, node: Node) -> str:
        kids, seps = node.kids, node.ops
        if seps == [":"] and kids[0].kind == "name" and _maps(kids[1]):
            a, b = kids[1].kids
            return self.w("maps").format(f=self(kids[0]), a=self(a), b=self(b))
        out = ""
        for k, kid in enumerate(kids):
            sep = seps[k - 1] if k else ""
            if kid.kind == "etc":
                said = self.w("upto") if k + 1 < len(kids) else self.w("etc")
            else:
                said = self(kid)
            if k and kids[k - 1].kind == "etc":
                out += f" {said}"
            elif k:
                out += f"{sep} {said}"
            else:
                out = said
        return out

    def _rel(self, node: Node) -> str:
        out = [self(node.kids[0])] if node.kids[0].kind != "none" else []
        for op, kid in zip(node.ops, node.kids[1:], strict=True):
            if not out and op in BARE:
                out.append(_pick(BARE[op], self.lang))
            else:
                out.append(self.w(op))
            if kid.kind != "none":
                out.append(self(kid))
        return " ".join(out)

    def _add(self, node: Node) -> str:
        out = [self(node.kids[0])]
        for op, kid in zip(node.ops, node.kids[1:], strict=True):
            out += [self.w(op), self(kid)]
        return " ".join(out)

    def _neg(self, node: Node) -> str:
        return f"{self.w(node.text)} {self(node.kids[0])}"

    def _mul(self, node: Node) -> str:
        kids, ops = node.kids, node.ops
        if len(kids) == 2 and ops == ["/"] and kids[0].kind == kids[1].kind == "num":
            known = FRACTIONS.get((kids[0].text, kids[1].text))
            if known:
                return _pick(known, self.lang)
        out = [self.factor(kids[0]) if len(kids) > 1 else self(kids[0])]
        for k, (op, kid) in enumerate(zip(ops, kids[1:], strict=True)):
            last = k == len(ops) - 1
            said = self.factor(kid) if _is_group(kid) or not last else self.tail(kid)
            if op == "/" and kid.kind == "group" and kid.kids[0].kind == "mul":
                out += [self.w(op), f"{self.w('quantity')} {self(kid.kids[0])},"]
            elif op:
                out += [self.w(op), said]
            elif kid.kind == "name" and _is_differential(kid.text):
                out.append(said)  # the dx of an integral
            elif _is_group(kid) or _is_group(kids[k]) or said.startswith(ARTICLED):
                out += [self.w("*"), said]
            else:
                out.append(said)
        return " ".join(out)

    def _pow(self, node: Node) -> str:
        base, exponent = node.kids
        said = self.factor(base)
        if exponent.kind == "num" and exponent.text == "2":
            return f"{said} {self.w('squared')}"
        if exponent.kind == "num" and exponent.text == "3":
            return f"{said} {self.w('cubed')}"
        if exponent.kind == "name" and exponent.text == "T":
            return f"{said} {self.w('transpose')}"
        return f"{said} {self.w('power')} {self.tail(exponent)}"

    def _sub(self, node: Node) -> str:
        base, sub = node.kids
        if base.kind == "name" and base.text == "log":
            return self.w("log-base").format(b=self(sub))
        said = self(base)
        if sub.kind == "name" and (
            sub.text in WORD_SUBSCRIPTS
            or (len(sub.text) > 1 and sub.text.isalpha() and sub.text not in GREEK_NAMES)
        ):
            if self.lang == "es" and sub.text in WORD_SUBSCRIPTS_ES:
                return f"{said} {WORD_SUBSCRIPTS_ES[sub.text]}"
            return f"{said} {speak_name(sub.text, self.lang)}"
        return f"{said} {self.w('sub')} {self.tail(sub)}"

    def _prime(self, node: Node) -> str:
        count = int(node.text)
        if count > 3:
            raise _Unsaid("more than three primes")
        return f"{self.factor(node.kids[0])} {self.w(f'prime{count}')}"

    def _fact(self, node: Node) -> str:
        return f"{self.factor(node.kids[0])} {self.w('factorial')}"

    def _call(self, node: Node) -> str:
        fn, args = node.kids[0], node.kids[1:]
        said = ", ".join(self(a) for a in args)
        if args and args[-1].compound:
            said += ","
        if fn.kind == "name" and fn.text in FUNCTIONS:
            return f"{_pick(FUNCTIONS[fn.text], self.lang)} {said}".strip()
        if fn.kind == "sub" and fn.kids[0].kind == "name" and fn.kids[0].text == "log":
            return f"{self(fn)} {self.w('of')} {said}"
        if not args:
            return self(fn)
        return f"{self(fn)} {self.w('of')} {said}"

    def _app(self, node: Node) -> str:
        fn, operand = node.kids
        if fn.kind == "sub":
            return f"{self(fn)} {self.w('of')} {self.tail(operand)}"
        return f"{_pick(PREFIX[fn.text], self.lang)} {self.tail(operand)}"

    def _index(self, node: Node) -> str:
        base, args = node.kids[0], node.kids[1:]
        return f"{self(base)} {self.w('at')} {', '.join(self(a) for a in args)}"

    def _list(self, node: Node) -> str:
        brackets, items = node.text, node.kids
        if not items:
            return self.w("empty-list")
        said = [self(i) for i in items]
        if brackets in ("[)", "(]") and len(items) == 2:
            a = f"{said[0]}, {self.w('included' if brackets[0] == '[' else 'excluded')},"
            b = f"{said[1]}, {self.w('included' if brackets[1] == ']' else 'excluded')}"
            return self.w("interval").format(a=a, b=b)
        if brackets in ("[)", "(]"):
            raise _Unsaid("a half-open interval of more than two ends")
        if brackets == "[]" and items and all(i.kind == "list" and i.text == "[]" for i in items):
            rows = [", ".join(self(c) for c in i.kids) for i in items]
            joined = "; ".join(rows[:-1]) + f"; {self.w('and')} {rows[-1]}"
            return f"{self.w('matrix')} {joined if len(rows) > 1 else rows[0]}"
        if brackets == "[]" and len(items) == 2:
            return self.w("interval").format(a=said[0], b=said[1])
        if brackets == "[]":
            return f"{self.w('list')} {', '.join(said)}"
        return f"{self.w('pair' if len(items) == 2 else 'tuple')} {', '.join(said)}"

    def _set(self, node: Node) -> str:
        if not node.kids:
            return self.w("empty-set")
        if node.ops == [":"] and len(node.kids) == 2:
            a, b = (self(k) for k in node.kids)
            return self.w("such-that").format(a=a, b=b)
        return f"{self.w('set')} {', '.join(self(i) for i in node.kids)}"

    def _abs(self, node: Node) -> str:
        inner = node.kids[0]
        key = "size" if inner.kind == "name" and inner.text.isupper() else "abs"
        return f"{self.w(key)} {self.tail(inner)}"

    def _norm(self, node: Node) -> str:
        return f"{self.w('norm')} {self.tail(node.kids[0])}"

    def _big(self, node: Node) -> str:
        sub, sup, body = node.kids
        head = _pick(BIG[node.text], self.lang)
        es = self.lang == "es"
        of = f" {self.w('of')} {self.tail(body)}" if body.kind != "none" else ""
        if node.text == "lim":
            if sub.kind == "none":
                return f"{head}{of}"
            when = "cuando" if es else "as"
            return f"{head} {when} {self(sub)}{of}"
        if sub.kind != "none" and sup.kind != "none":
            frm, to = ("desde", "hasta") if es else ("from", "to")
            return f"{head} {frm} {self._bare(sub)} {to} {self(sup)}{of}"
        if sub.kind != "none":
            over = "sobre" if es else "over"
            return f"{head} {over} {self._bare(sub)}{of}"
        return f"{head}{of}"

    def _bare(self, node: Node) -> str:
        """``i=1`` under a sum: "i equals 1" / "i igual a 1"."""
        if node.kind == "rel" and node.ops == ["="] and self.lang == "es":
            return f"{self(node.kids[0])} igual a {self(node.kids[1])}"
        return self(node)

    def _deriv(self, node: Node) -> str:
        partial = node.text == "partial"
        what, var = node.kids[0], node.kids[1]
        prefix = "pderiv" if partial else "deriv"
        x = self(var)
        if what.kind != "none":
            return self.w(f"{prefix}-of").format(f=self(what), x=x)
        if len(node.kids) == 3:
            return f"{self.w(f'{prefix}-wrt').format(x=x)} {self.tail(node.kids[2])}"
        return self.w(f"{prefix}-alone").format(x=x)


ARTICLED = ("the ", "el ", "la ", "e to ", "e elevado")
"""A reading that starts like this is joined to the factor before it by "times"."""


def _is_differential(text: str) -> bool:
    return text[:1] == "d" and len(text) > 1 and _is_variable(text[1:])


def _is_group(node: Node) -> bool:
    return node.kind == "group" and node.kids[0].compound


def speak_name(text: str, lang: str) -> str:
    """One name: a Greek letter by its name, ``dx`` as "d x", ``node.next`` as "node dot
    next", ``find_min`` as "find min", ``OrderedDict`` as "Ordered Dict"."""
    if text in NAMES:
        return _pick(NAMES[text], lang)
    dunder = re.fullmatch(r"__(\w+?)__", text)
    if dunder:
        return word("dunder", lang).format(name=speak_name(dunder.group(1), lang))
    if text.startswith("_") and text.strip("_"):
        return word("underscore", lang).format(name=speak_name(text.lstrip("_"), lang))
    if text in GREEK:
        name = GREEK[text]
        return GREEK_ES.get(name, name) if lang == "es" else name
    if text.lower() in GREEK.values() and lang == "es":
        return GREEK_ES.get(text.lower(), text)
    if "." in text:
        return f" {word('dot', lang)} ".join(speak_name(p, lang) for p in text.split("."))
    if text.startswith("∂") and len(text) > 1:
        return f"{word('partial', lang)} {speak_name(text[1:], lang)}"
    if re.fullmatch(r"d[a-zA-Z]", text) or (text[:1] == "d" and text[1:] in GREEK):
        return f"d {speak_name(text[1:], lang)}"
    m = re.fullmatch(r"([A-Za-z])(\d+)", text)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    if "-" in text or "_" in text:
        return " ".join(speak_name(p, lang) for p in re.split(r"[-_]", text) if p)
    return re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text)


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r",(\s*,)+", ",", text)
    return text.rstrip(",").strip()


PLAIN_WORDS = re.compile(
    r"[^\W\d_]+(?:['’-][^\W\d_]+)*(?:[ ,;:!?]+[^\W\d_]+(?:['’-][^\W\d_]+)*)*[.!?]?"
)


def _plain(text: str) -> bool:
    """A span of words, read as it is: ``hash table``, ``don't``, ``árbol``."""
    if not PLAIN_WORDS.fullmatch(text) or any(c in GREEK for c in text):
        return False
    if not all(c.isalpha() or c in " ,;:!?.'’-" for c in text):
        return False  # x², a superscript is a power
    words = re.findall(r"[^\W\d_]+", text)
    if len(words) == 1 and (len(words[0]) == 1 or text in NAMES or text in FUNCTIONS):
        return False
    return not any(w in NAMES or w in BIG for w in words)


def say(formula: str, lang: str, *, partial: bool = False) -> Said:
    """Read ``formula`` in ``lang``. ``partial`` accepts a relation with nothing on its right
    (``Φ =`` before prose goes on)."""
    text = formula.strip()
    if text.endswith(".") and not text.endswith("..."):
        text = text[:-1].rstrip()
    if not text:
        return Said("", True)
    if lang not in LANGS:
        return Said(text, False, f"no rules for the language {lang!r}")
    if _plain(text):
        return Said(re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text), True)
    lone = _ALIASES.get(text, text)
    if lone in _W and lone in RELATIONS | ADDITIVE | MULTIPLICATIVE:
        if partial and lone in RELATIONS:  # prose: `a` = `b`
            return Said(word(lone, lang), True)
        return Said(_pick(LONE.get(lone, BARE.get(lone, _W[lone])), lang), True)
    text = ONE_SIDED.sub(lambda m: f"->{m.group(2)} {m.group(1)}", text)
    if FILE_NAME.search(text) or "://" in text:
        return Said(_fallback(text, lang), False, "a file name or a URL")
    try:
        tree = _Parser(tokens(text), partial).parse()
        return Said(_contract(_tidy(_Speaker(lang)(tree)), lang), True)
    except _Unsaid as exc:
        return Said(_fallback(text, lang), False, str(exc))
    except (IndexError, KeyError, ValueError, AttributeError) as exc:
        return Said(_fallback(text, lang), False, f"no rule: {exc}")


def _contract(text: str, lang: str) -> str:
    """Spanish joins "de el" and "a el": "la norma del gradiente"."""
    if lang != "es":
        return text
    return re.sub(r"\b([Aa]) el\b", r"\1l", re.sub(r"\b([Dd]e) el\b", r"\1l", text))


def _fallback(text: str, lang: str) -> str:
    """A best effort: every known symbol in words, brackets dropped, the rest as written."""
    out: list[str] = []
    for piece in re.split(r"(\s+)", text):
        if not piece.strip():
            continue
        bare = piece.strip("()[]{}")
        if bare in _W and bare in ADDITIVE | MULTIPLICATIVE | RELATIONS:
            out.append(word(bare, lang))
            continue
        for sym, (en, es) in _SYMBOL_WORDS.items():
            piece = piece.replace(sym, f" {es if lang == 'es' else en} ")
        for letter in GREEK:
            if letter in piece:
                piece = piece.replace(letter, f" {speak_name(letter, lang)} ")
        out.append(re.sub(r"[()\[\]{}`|#~\"'@$\\_^]", " ", piece))
    return _tidy(" ".join(out))


_SYMBOL_WORDS: dict[str, tuple[str, str]] = {
    "<=": BARE["<="],
    ">=": BARE[">="],
    "!=": BARE["!="],
    "->": _W["->"],
    "≤": BARE["<="],
    "≥": BARE[">="],
    "≠": BARE["!="],
    "≈": BARE["≈"],
    "→": _W["->"],
    "±": _W["±"],
    "×": _W["*"],
    "∞": NAMES["∞"],
    "^": _W["power"],
    "=": BARE["="],
    "<": BARE["<"],
    ">": BARE[">"],
}


# --- formulas in prose -------------------------------------------------------------------

_CALLED = "|".join(sorted((re.escape(f) for f in FUNCTIONS if f.isalnum()), key=len)[::-1])
STRONG = re.compile(
    r"[\^=<>≤≥≈≠→±×·∞∑∫√∇∂]|[α-ωΑ-Ω]|[a-zA-Z0-9]_[\w{]|(?<!\w)[a-zA-Z]'|[²³⁴ⁿ]|\d\("
    rf"|(?<![\w.])(?:[a-zA-Z]|{_CALLED})\(|^[-−]\d"
)
"""A word that is certainly a formula, or part of one."""
WEAK = re.compile(
    r"(?:\d+(?:[.,]\d+)?[a-zA-Z]?|[a-zA-Z]|\d+/\d+|log2?|ln|sin|cos|exp|sqrt|lim|sum|mod|"
    r"[-+*/%&]|\.\.\.|…|[()]+)"
)
"""A word a formula may hold that prose holds too: a number, one letter, an operator."""
QUOTES = "\"'“”‘’«»"
ARTICLES = frozenset({"a", "A", "I", "y", "o", "e", "u"})


def formulas(prose: str) -> list[tuple[int, int]]:
    """Where the formulas in ``prose`` are: runs of words that are math, one of them certainly
    so (``Φ = 2n - c``, ``x^p``, ``O(1)``) or an operator between two (``n - 1``); the words
    around them are prose. A run ends with its sentence."""
    words = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", prose)]
    runs: list[tuple[int, int]] = []
    k = 0
    while k < len(words):
        if _kind(words[k][2]) == "":
            k += 1
            continue
        j = k
        while j < len(words) and _kind(words[j][2]):
            j += 1
            if words[j - 1][2][-1] in ".;:!?" and not words[j - 1][2].endswith("..."):
                break
        run = words[k:j]
        while run and _kind(run[0][2]) != "strong" and not _joined(run, 0):
            run = run[1:]
        while run and _kind(run[-1][2]) != "strong" and not _joined(run, len(run) - 1):
            if _depth(run[:-1]) > 0:
                break  # O(n log 100): the bracket closes the formula
            run = run[:-1]
        if any(_kind(w) == "strong" or _is_op(w) for _, _, w in run):
            start, end = _trim(prose, run[0][0], run[-1][1])
            if end > start:
                runs.append((start, end))
        k = j
    return runs


def _depth(run: list[tuple[int, int, str]]) -> int:
    text = " ".join(w for _, _, w in run)
    return text.count("(") - text.count(")")


def _is_op(text: str) -> bool:
    return _core(text) in ("+", "-", "*", "/", "%")


def _core(text: str) -> str:
    if text.strip(QUOTES + "(),") in ("...", "…"):
        return "..."
    return text.strip(QUOTES).rstrip(".,;:!?").strip(QUOTES).lstrip("(")


def _kind(text: str) -> str:
    core = _core(text)
    if not core:
        return ""
    if STRONG.search(core) and not re.fullmatch(r"[^\W\d_]+['’][^\W\d_]+", core):
        return "strong"
    if core in ARTICLES:
        return "article"
    if WEAK.fullmatch(core.rstrip(")")):
        return "weak"
    return ""


def _joined(run: list[tuple[int, int, str]], k: int) -> bool:
    """A word that may be prose stays in a formula when an operator or a strong word is next
    to it, and an operator when math is on both sides of it."""
    if _is_op(run[k][2]):
        return 0 < k < len(run) - 1
    return any(
        0 <= n < len(run) and (_is_op(run[n][2]) or _kind(run[n][2]) == "strong")
        for n in (k - 1, k + 1)
    )


def _trim(prose: str, start: int, end: int) -> tuple[int, int]:
    """Without the sentence's punctuation, its quotes and the brackets that are prose's, not
    the formula's."""
    edge = ".,;:!?" + QUOTES
    while True:
        while end > start and prose[end - 1] in edge and not prose[start:end].endswith("..."):
            end -= 1
        while start < end and prose[start] in QUOTES:
            start += 1
        text = prose[start:end]
        if text.startswith("(") and text.count("(") > text.count(")"):
            start += 1
        elif text.endswith(")") and text.count(")") > text.count("("):
            end -= 1
        else:
            return start, end


def say_prose(
    prose: str, lang: str, lookup: Callable[[str], str | None] | None = None
) -> tuple[str, list[tuple[str, Said]]]:
    """``prose`` with each formula in words, and every formula read with its reading. A
    formula ``lookup`` knows (the book's spoken map) is read its way, confidently."""
    out: list[str] = []
    found: list[tuple[str, Said]] = []
    last = 0
    for start, end in formulas(prose):
        formula = prose[start:end]
        known = lookup(formula) if lookup else None
        said = Said(known, True) if known is not None else say(formula, lang, partial=True)
        found.append((formula, said))
        out += [prose[last:start], said.text]
        last = end
    out.append(prose[last:])
    return "".join(out), found
