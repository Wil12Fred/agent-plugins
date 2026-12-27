"""Saying a formula in words: the rules a book's spoken text falls back on.

A book writes its math as text (``O(n log n)``, ``x^(p - 1)``, ``Φ(D_i) ≥ 0``), in code spans
or in prose. :func:`say` reads one such formula in English or Spanish, deterministically:
``O(n)`` is "big O of n", ``n^3`` "n cubed", ``Θ(log n)`` "theta of log n", never "O
parenthesis n". What it cannot read with confidence (a parse it does not finish, a symbol it
does not know, a file name, a string) it still reads as best it can, and says so, so that a
writer can give that text its words in the book's spoken map.

:func:`say_prose` finds the formulas in a run of prose (``Φ = 2n - c``, ``α ≤ 1``, ``x^p``,
``O(1)``, ``n³``, ``y = mx + b``) and reads each, leaving the words around them as they are;
a symbol it leaves behind is reported as not said.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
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
FIELDS = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*){2,}")
"""``a.b.c``: fields of fields, not a file name ``x.c``."""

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
    "∼": ("is distributed as", "se distribuye como"),
    "¦": ("given", "dado"),
    "⨯": ("by", "por"),
    "->": ("goes to", "va a"),
    "->lim": ("tends to", "tiende a"),
    "->ptr": ("arrow", "flecha"),
    "=>": ("implies", "implica"),
    "<=>": ("if and only if", "si y solo si"),
    "∈": ("is in", "pertenece a"),
    "∉": ("is not in", "no pertenece a"),
    ":=": ("is defined as", "se define como"),
    "+=": ("is increased by", "se incrementa en"),
    "-=": ("is decreased by", "se reduce en"),
    "*=": ("is multiplied by", "se multiplica por"),
    "≪": ("is much less than", "es mucho menor que"),
    "≫": ("is much greater than", "es mucho mayor que"),
    "<<": ("shifted left by", "desplazado a la izquierda en"),
    ">>": ("shifted right by", "desplazado a la derecha en"),
    "⊆": ("is a subset of", "es subconjunto de"),
    "⊂": ("is a proper subset of", "es subconjunto propio de"),
    "⊇": ("is a superset of", "es superconjunto de"),
    "⊃": ("is a proper superset of", "es superconjunto propio de"),
    "∧": ("and", "y"),
    "∨": ("or", "o"),
    "∀": ("for all", "para todo"),
    "∃": ("there exists", "existe"),
    "¬": ("not", "no"),
    "∈q": ("in", "en"),
    "|->": ("maps to", "se asigna a"),
    "=/=>": ("does not imply", "no implica"),
    "->+": ("tends from the right to", "tiende por la derecha a"),
    "->-": ("tends from the left to", "tiende por la izquierda a"),
    "/=": ("is divided by", "se divide entre"),
    # arithmetic
    "+": ("plus", "más"),
    "-": ("minus", "menos"),
    "±": ("plus or minus", "más o menos"),
    "∪": ("union", "unión"),
    "∩": ("intersection", "intersección"),
    "xor": ("xor", "xor"),
    "∖": ("minus", "menos"),
    "*": ("times", "por"),
    "/": ("over", "entre"),
    "÷": ("divided by", "dividido entre"),
    "//": ("integer-divided by", "en división entera entre"),
    "%": ("mod", "módulo"),
    "mod": ("mod", "módulo"),
    "percent": ("percent", "por ciento"),
    "launched": ("launched with", "lanzado con"),
    "reference": ("reference", "referencia"),
    "pointer": ("pointer", "puntero"),
    "array": ("array", "arreglo"),
    "applied": ("applied to", "aplicado a"),
    "&": ("bitwise and", "y bit a bit"),
    ".": ("dot", "punto"),
    "maps": ("{f} maps {a} to {b}", "{f} va de {a} a {b}"),
    "such-that": ("the set of {a} such that {b}", "el conjunto de {a} tales que {b}"),
    "dunder": ("dunder {name}", "dunder {name}"),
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
    "inverse": ("inverse", "inversa"),
    "quantity": ("the quantity", "la cantidad"),
    "end": ("end of quantity", "fin de la cantidad"),
    "end-pow": ("end of exponent", "fin del exponente"),
    "end-sub": ("end of subscript", "fin del subíndice"),
    "point": ("point", "punto"),
    "..": ("to", "a"),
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
    "braces": ("braces", "llaves"),
    "template": ("double braces", "llaves dobles"),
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
    "grad-wrt": ("the gradient with respect to {x}", "el gradiente respecto de {x}"),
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
    "<<": ("shift left", "desplazamiento a la izquierda"),
    ">>": ("shift right", "desplazamiento a la derecha"),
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
    "log*": ("the iterated log of", "el logaritmo iterado de"),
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
    "⌊": ("the floor of", "el piso de"),
    "⌈": ("the ceiling of", "el techo de"),
    "ceil": ("the ceiling of", "el techo de"),
    "len": ("the length of", "la longitud de"),
    "det": ("the determinant of", "el determinante de"),
    "grad": ("the gradient of", "el gradiente de"),
    "∇": ("the gradient of", "el gradiente de"),
}
"""Functions with a reading of their own, applied with parentheses or before an operand."""

PREFIX = {
    "log": ("log", "logaritmo de"),
    "log*": ("log star of", "logaritmo iterado de"),
    "ln": ("the natural log of", "logaritmo natural de"),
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
    "Θ": ("theta", "theta"),
    "Ω": ("big omega", "omega grande"),
    "sqrt": ("square root", "raíz cuadrada"),
    "∅": ("the empty set", "el conjunto vacío"),
    "log*": ("log star", "logaritmo iterado"),
}
"""Names with a reading of their own when they stand alone."""

RELATIONS = frozenset(
    {
        "=",
        "==",
        "<",
        ">",
        "<=",
        ">=",
        "!=",
        "≈",
        "∼",
        "¦",
        "->",
        "=>",
        "<=>",
        "∈",
        "∉",
        ":=",
        "+=",
        "-=",
    }
    | {"*=", "/=", "<<", ">>", "|->", "=/=>", "->+", "->-", "≪", "≫", "⊆", "⊂", "⊇", "⊃"}
    | {"∧", "∨", "->lim", "->ptr", ".."}
)
ADDITIVE = frozenset({"+", "-", "±"})
BINARY = ADDITIVE | {"∪", "∩", "xor", "∖"}
"""Operators read between two terms at the level of a sum."""
EXPECTATION: dict[str, tuple[str, str]] = {
    "E": ("the expected value of", "el valor esperado de"),
    "Var": ("the variance of", "la varianza de"),
    "Cov": ("the covariance of", "la covarianza de"),
    "Pr": ("the probability of", "la probabilidad de"),
}
"""``E[X]``: an operator on a random variable, not an index."""
MULTIPLICATIVE = frozenset({"⨯", "*", "/", "÷", "//", "%", "mod", "&", "."})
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
}

_OPERATORS = sorted(
    [
        "<=>",
        "...",
        "..",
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
        "∼",
        "¦",
        "⨯",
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
        "⊆",
        "⊂",
        "⊇",
        "⊃",
        "∪",
        "∩",
        "∖",
        "∀",
        "∃",
        "¬",
        "⌊",
        "⌋",
        "⌈",
        "⌉",
        "≪",
        "≫",
        "∧",
        "∨",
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
LEADING_DECIMAL = re.compile(r"\.\d+(?![\w.])")
"""``.5``, where nothing before it makes the dot a member's (``v.5``): "point 5", as written:
a text may be about the zero it lacks."""
THOUSANDS = re.compile(r"[1-9]\d{0,2}(?:,\d{3})+(?![\d,])")
"""``1,000``: one number, outside brackets (``[1,100]`` is an interval)."""
HYPHENATED = re.compile(r"[A-Za-z]{2,}(?:-[A-Za-z]{2,})+")
DOTTED = re.compile(r"[^\W\d][\w]*(?:\.[^\W\d][\w]*)+")
_GREEK_CHARS = "".join(GREEK)
_SUP_CHARS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱ"
_SUB_CHARS = "₀₁₂₃₄₅₆₇₈₉ᵢⱼₙₖ"
_LATIN = rf"[^\W\d_{_GREEK_CHARS}{_SUP_CHARS}{_SUB_CHARS}]"
NAME = re.compile(
    rf"[∂d][{_GREEK_CHARS}](?![{_GREEK_CHARS}])"  # dθ, ∂φ: a differential
    rf"|∂?[{_GREEK_CHARS}]"  # one Greek letter: αβ is alpha beta, πr is pi r
    rf"|∂?{_LATIN}(?:{_LATIN}|\d)*"  # n² is n then ², not a name "n²"
)
SUP_RUN = re.compile(f"[{_SUP_CHARS}]+")
SUB_RUN = re.compile(f"[{_SUB_CHARS}]+")
IDENTIFIER = re.compile(r"_*[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+(?![\w{])")
"""``pthread_mutex_t``, ``find_min``: a name in code, read as its words, not a subscript."""
CONTRACTED = re.compile(
    r"(?:[Ii]['’](?:m|d|ll|ve)|[A-Za-z]+n['’]t|[A-Za-z]{2,}['’](?:d|ll|ve|re)|[A-Za-z]+['’]s)(?![\w'’(])"
)
"""``I've``, ``don't``, ``x's``: an apostrophe, never a prime. ``f'g`` and ``u'v`` are
products with a derivative."""
UNDERSCORED = re.compile(r"_+[A-Za-z0-9]\w*")


def _identifier(text: str) -> bool:
    """Whether ``a_b`` is a name in code, not a subscript: more than one underscore with a
    word in it, or a word on both sides (``find_min``; ``x_max``, ``log_10`` and ``a_i`` are
    subscripts)."""
    parts = text.strip("_").split("_")
    if parts[0] in BIG or parts[0] in PREFIX or parts[0] in FUNCTIONS:
        return False
    if len(parts) > 2:
        return any(len(p) > 1 for p in parts)
    return len(parts[0]) > 1 and len(parts[1]) > 1


SIZE_OR_TIMES = re.compile(
    r"(?<=[\d)%]) x (?=[\d(]|sqrt\(|SE\b)|(?<=[\d)%])x(?=\d+(?:[.,]\d+)?(?:x\d|\s*[=+]))"
)
REGION = re.compile(r"(?:[\d.,()%\s+\-*/=^x±×√$€]|sqrt|SE\b)*")
DISTRIBUTED = re.compile(
    r"~(?=\s*(?:N|Normal|Bin(?:omial)?|Pois(?:son)?|Exp(?:onential)?|U|Unif(?:orm)?|t|Beta|Gamma|"
    r"Ber(?:noulli)?|Geom(?:etric)?|Dir(?:ichlet)?|Cat(?:egorical)?|chi2?|F)(?:_\w+)?\s*\()"
)
GIVEN = re.compile(
    r"(?<![A-Za-z])((?:P|Pr|p|q|E|H|I|Var|Cov|sd)(?:_\w+)?[(\[][^()\[\]|]*)\|([^()\[\]|]*[)\]])"
)
EVENT = re.compile(
    r"\bPr?\((?=[^()]*\s(?:and|or|not|given|y|o|no|dado)\s)[\w\s,'^]{1,60}\)"
    r"|(?<![A-Za-z])[A-Za-z]\w*[(\[][^()\[\]¦]{1,60}¦[^()\[\]¦]{1,60}[)\]]"
)
"""``P(A and B)``, ``P(y = 1 | group)``: the probability of an event, one formula."""
WITHOUT = "s\u0131n"
"""The Spanish word "sin" in an event (``P(sin lluvia)``), which is no sine."""
OF = "d\u0435"
"""The Spanish word "de" in an event, which is no differential of e."""


def _signs(text: str, lang: str) -> str:
    """``text``, as long as it was, with the signs that stand for others written as they are
    meant: ``+-`` as ``±``; an ``x`` between numbers as a product, or as the "by" of a size
    (``a 2 x 2 table``); ``X ~ N(0, 1)`` as "is distributed as"; ``P(A | B)`` as "given"."""

    def times(m: re.Match[str]) -> str:
        before = text[: m.start()]
        if re.search(r"(?:int|∫|sum|∑|prod|∏)_?\S*$", before):
            return m.group(0)  # int_0^2 x (2x - 1) dx: x is the variable
        group = re.search(r"\(([^()]*)\)$", before)
        if group and re.search(r",\s|[^\W\d_]{3,}\s+[^\W\d_]{3,}", group.group(1)):
            return m.group(0)  # a tuple, or words in brackets
        left = REGION.match(before[::-1].replace("trqs", "    ").replace("ES", "  "))
        right = REGION.match(text, m.end())
        assert left and right  # an empty match is one
        around = text[m.start() - left.end() : right.end()]
        sums = re.search(r"\d[.,]\d|[=+/^%±√]|sqrt|SE|\s-\s", around)
        power = re.match(r"[\d.]+[eE][-+]?\d", text[m.end() :])  # 2 x 1e6
        bare = before[-1:].isdigit() and text[m.end()].isdigit() and not (sums or power)
        return m.group(0).replace("x", "⨯" if bare and lang != "es" else "×")

    if "x" in text:
        text = SIZE_OR_TIMES.sub(times, text)
    text = re.sub(r"(?<=[\w)%])(\s)\+-(?=\s?[\w.(])", r"\1± ", text)
    text = DISTRIBUTED.sub("∼", text)
    if lang == "es":
        text = re.sub(
            r"\bPr?\([^()]*\)",
            lambda m: re.sub(
                r"\bsin(?= ([^\W\d_]{3,}))",
                lambda s: s.group(0) if _mathword(s.group(1)) else WITHOUT,
                re.sub(r"(?<=[^\W\d_]\s)de(?=\s[^\W\d_]{2,})", OF, m.group(0)),
            ),
            text,
        )
    return GIVEN.sub(r"\1¦\2", text)


def _unsigned(text: str) -> str:
    """The marks no formula took, as they were written."""
    for mark, sign in (
        (OF, "de"),
        (WITHOUT, "sin"),
        ("∼", "~"),
        ("¦", "|"),
        ("⨯", "x"),
        (THOUSAND, "."),
        (COMMA, ","),
    ):
        text = text.replace(mark, sign)
    return text


THOUSAND = "\u066c"
"""The dot of a Spanish thousand (``2.000``), where the text writes decimals with a comma."""
COMMA = "\u066b"
"""A decimal comma, once :func:`_decimal_commas` has told it from a list's."""
SHARE = r"[wpvm]/[wpvm](?!\w)"
"""``w/w``, ``p/p``, ``w/v``: what a concentration is a percentage of."""
MODULO = re.compile(
    rf"(?P<left>\s*)%(?P<right>\s*)(?!\(?{SHARE})(?=-?[\w$]|\((?![^()]*[^\W\d_]{{3}}))"
)


def _is_percent(text: str, at: int, *, prose: bool = False) -> bool:
    """Whether the ``%`` after the number that ends at ``at`` is a percentage: ``5 %``,
    ``0.4 % w/w``, ``95% 5.99``. It is a modulo only between two operands, spaced on both
    sides or on neither (``17 % 5``, ``17%n``). In prose a lone Spanish "y", "o", "a", "e" or
    "u" after it is a word, not an operand (``entre 5 % y 10 %``)."""
    if not re.match(r"\s?%", text[at:]):
        return False
    m = MODULO.match(text, at)
    if not m or (not m.group("left") and m.group("right")):
        return True
    return prose and re.match(r"[yoaeu](?!\w)", text[m.end() :]) is not None


def _decimal_commas(text: str) -> str:
    """A Spanish formula with its decimal commas marked (``16,5 / 2``). In a call, an index,
    a set or brackets of numbers alone (``f(1,2)``, ``(0,1)``) a comma parts two items, as in
    a longer list (``1,2,3``)."""
    opened: list[int] = []
    inside: dict[int, int] = {}
    for i, c in enumerate(text):
        if c in "([{":
            opened.append(i)
        elif c in ")]}" and opened:
            opened.pop()
        elif c == "," and opened:
            inside[i] = opened[-1]

    def mark(m: re.Match[str]) -> str:
        comma = m.end(1)
        if comma in inside:
            at = inside[comma]
            content = re.split(r"[()\[\]{}]", text[at + 1 :])[0]
            called = at > 0 and (text[at - 1].isalnum() or text[at - 1] in "_)]")
            if text[at] != "(" or called or re.fullmatch(r"[-\d.,\s]+", content):
                return m.group(0)
        return f"{m.group(1)}{COMMA}{m.group(2)}"

    marked = re.sub(
        r"(?<![\w.,])(\d+),(?!\d{3}(?!\d)(?<!\b0,\d{3}))(\d+)(?=[eE][-+]?\d|(?![\w,]|\.\d))",
        mark,
        text,
    )
    if COMMA not in marked or re.search(r"(?<![\w.,])[1-9]\d{0,2},000(?!\d)", marked):
        return marked  # "2,131" alone, or beside "8,000", is of thousands
    marked = re.sub(r"(?<![\w.,])(\d{1,3}),(\d{3})(?![\w,]|\.\d)", mark, marked)
    return re.sub(
        r"(?<![\w.,])[1-9]\d{0,2}(?:\.\d{3})+(?![\w.]\w|,\d)",
        lambda m: m.group(0).replace(".", THOUSAND),
        marked,
    )


ACCENTED = re.compile(
    r"(?<![^\W_])(?:[ᾱŷ]|[α-ω][\u0302\u0304]|[a-zA-Z][\u0302\u0304](?!_))(?![^\W_])(?:_(\d+))?"
)
"""A letter with a bar or a hat over it, an average or an estimate: ``ᾱ_t``, ``ε̂``, ``x̄``."""


def _accent(m: re.Match[str]) -> str:
    """``ᾱ`` as ``α_bar``, which has a reading."""
    marked = unicodedata.normalize("NFD", m.group(0))
    below = f"_{{{m.group(1)}}}" if m.group(1) else ""
    return f"{marked[:1]}_{'hat' if marked[1:2] == HAT else 'bar'}{below}"


HAT = "\u0302"
GROUPED = re.compile(r"(?<![\w)\]])\(([^()\[\]{}]*)")
OPERATED = re.compile(r"\s[-−+*/×·÷]\s")


def _thousands_grouped(text: str) -> str:
    """``text`` without the commas of thousands in a bracket that holds a calculation
    (``(720,000 - 300,000) / 300,000``): there they part no items, as in ``(1,100)``."""
    return GROUPED.sub(
        lambda m: (
            re.sub(
                r"(?<![\d.,])[1-9]\d{0,2}(?:,\d{3})+(?![\d,])",
                lambda n: n.group(0).replace(",", ""),
                m.group(0),
            )
            if OPERATED.search(m.group(1))
            else m.group(0)
        ),
        text,
    )


GENERIC = re.compile(r"[A-Za-z_](?:[\w.]|::)*(?<=[A-Za-z0-9])<")
LAUNCH = re.compile(r"([A-Za-z_]\w*)<<<([^<>]+)>>>")
"""``kernel<<<blocks, threads>>>(x)``: CUDA's launch of a kernel."""
ARGUMENT = re.compile(r"[\w\s:,.*&\[\]]*")
_TAGS = "a b i p em br hr li ol ul td th tr div img code span strong button"
TAGS = frozenset(_TAGS.split())
"""What an HTML tag holds: ``Hello<br>`` is no generic."""


def _generic(text: str, at: int) -> str:
    """The generic type that starts at ``at`` (``Map<String, List<int>>``), with a pointer or
    reference sign after it; ``""`` for anything else, a comparison (``a<b``) among them."""
    launch = LAUNCH.match(text, at)
    if launch:
        return launch.group(0)
    head = GENERIC.match(text, at)
    if not head or text[head.end() : head.end() + 1].isspace():
        return ""
    depth, k = 1, head.end()
    while k < len(text) and depth:
        depth += {"<": 1, ">": -1}.get(text[k], 0)
        k += 1
    inside = text[head.end() : k - 1]
    if depth or inside in TAGS or not ARGUMENT.fullmatch(re.sub(r"[<>]", "", inside)):
        return ""
    if re.match(r"[\w=]|\s*(?:[<>=]|[-+/]\s|\d)", text[k:]):
        return ""  # a<b, c>d: two comparisons
    sign = re.match(r"[&*]+(?=\s|[),;]|$)", text[k:])
    return text[at : k + (sign.end() if sign else 0)]


def _say_type(text: str, lang: str) -> str:
    """A type in words: ``Map<String, int>`` is "Map of String and int", ``float*`` "float
    pointer"."""
    text = text.strip()
    launch = LAUNCH.fullmatch(text)
    if launch:
        return (
            f"{speak_name(launch.group(1), lang)} {word('launched', lang)} "
            f"{_and([say(a, lang).text for a in launch.group(2).split(',')], lang)}"
        )
    for sign, key in (("&&", "reference"), ("&", "reference"), ("*", "pointer"), ("[]", "array")):
        if text.endswith(sign):
            return f"{_say_type(text[: -len(sign)], lang)} {word(key, lang)}"
    if not text.endswith(">"):
        return " ".join(
            w if w[0].isdigit() else speak_name(w, lang)
            for w in re.sub(r"::|\.\.\.", " ", text).split()
        )
    name, _, inside = text[:-1].partition("<")
    parts, depth = [""], 0
    for c in inside:
        depth += {"<": 1, ">": -1}.get(c, 0)
        if c == "," and not depth:
            parts.append("")
        else:
            parts[-1] += c
    said = _and([s for p in parts if (s := _say_type(p, lang))], lang)
    head = _say_type(name, lang)
    return f"{head} {word('of', lang)} {said}" if said else head


def _and(items: list[str], lang: str) -> str:
    """``a, b and c``."""
    joined = {"es": "y"}.get(lang, "and")
    return f" {joined} ".join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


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
        prev = text[i - 1] if i else ""
        if c == "_" and not (prev.isalnum() or prev in ")]}'∑∏∫∇"):
            under = UNDERSCORED.match(text, i)
            if under:
                found.append(Tok("name", under.group(0), spaced))
                spaced = False
                i = under.end()
                continue
        if c == "^" and spaced and text[i + 1 : i + 2].isspace():
            found.append(Tok("op", "xor", spaced))  # a ^ b in code: an exclusive or
            spaced = False
            i += 1
            continue
        if text.startswith("log*", i) and not prev.isalnum():
            found.append(Tok("name", "log*", spaced))
            spaced = False
            i += 4
            continue
        generic = None if prev and (prev.isalnum() or prev in "_\\?</.:") else _generic(text, i)
        if generic:
            found.append(Tok("name", generic, spaced))
            spaced = False
            i += len(generic)
            continue
        short = None if prev.isalnum() or prev == "_" else CONTRACTED.match(text, i)
        if short:
            found.append(Tok("name", short.group(0), spaced))
            spaced = False
            i = short.end()
            continue
        decimal = LEADING_DECIMAL.match(text, i)
        if decimal and not (prev.isalnum() or prev in (")", "]", "}", "_", ".", "'")):
            found.append(Tok("num", decimal.group(0), spaced))
            spaced = False
            i = decimal.end()
            continue
        ident = None if prev.isalnum() else IDENTIFIER.match(text, i)
        if ident and _identifier(ident.group(0)):
            found.append(Tok("name", ident.group(0), spaced))
            spaced = False
            i = ident.end()
            continue
        m = (
            (None if prev and prev in "[(,{" else THOUSANDS.match(text, i))
            or SUP_RUN.match(text, i)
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
        elif m and m.re in (NUMBER, THOUSANDS):
            kind, value = "num", m.group(0).replace(",", "")
            if m.re is NUMBER and (more := re.compile(rf"(?:{THOUSAND}\d+)+").match(text, m.end())):
                value, m = value + more.group(0).replace(THOUSAND, ""), more
            if m.re is not THOUSANDS and (
                rest := re.compile(rf"{COMMA}\d+(?:[eE][-+]?\d+)?").match(text, m.end())
            ):
                value, m = value + rest.group(0), rest
            if _is_percent(text, m.end()):
                value, m = f"{value}%", re.compile(r"\s?%").match(text, m.end()) or m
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
        if self.kind == "rel" and self.ops == ["¦"]:
            return False  # P of A given B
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
        self.bounds = 0
        """Inside a big operator's bounds: ``x -> 0`` under a limit tends to 0."""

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
            ops.append(self._relation(self.take()))
            if self.partial and self.tok.kind == "end":
                kids.append(Node("none"))
                break
            kids.append(self.add())
        return kids[0] if not ops else Node("rel", kids=kids, ops=ops)

    def _relation(self, tok: Tok) -> str:
        """An arrow by what it joins: ``x -> 0`` and ``lim_{x->a}`` tend; ``p->next`` is a
        pointer's arrow; ``E -> E + T`` and ``A -> B`` go to."""
        if tok.text != "->":
            return tok.text
        nxt = self.tok
        after = self.toks[self.i + 1] if nxt.kind != "end" else nxt
        before = self.toks[self.i - 2] if self.i >= 2 else tok
        if self.bounds or (
            before.kind != "num"  # 4096 -> 1024 is a change, not a limit
            and (
                nxt.kind == "num"
                or (nxt.kind == "op" and nxt.text == "∞")
                or (nxt.kind == "name" and nxt.text in ("inf", "infinity", "∞"))
                or (nxt.kind == "op" and nxt.text in ADDITIVE and after.kind == "num")
            )
        ):
            return "->lim"
        if (
            not tok.spaced
            and not nxt.spaced
            and nxt.kind == before.kind == "name"
            and len(nxt.text) > 1
            and nxt.text[0].islower()
        ):
            return "->ptr"
        return "->"

    def add(self) -> Node:
        kids = [self.mul()]
        ops: list[str] = []
        while self.tok.kind == "op" and self.tok.text in BINARY:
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
        if self.tok.kind == "op" and self.tok.text in ADDITIVE | {"¬"}:
            op = self.take().text
            return Node("neg", op, [self.unary()])
        if self.is_op("∀", "∃"):
            return self.quantifier()
        t = self.tok
        name = t.text if t.kind in ("name", "op") else ""
        nxt = self.toks[self.i + 1] if t.kind != "end" else t
        if name == "int" and not (nxt.kind == "op" and nxt.text in ("_", "^") and not nxt.spaced):
            name = ""  # int x in C is a type; int_0^1 is an integral
        if name in BIG and not (nxt.text == "(" and name in ("max", "min")):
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

    def quantifier(self) -> Node:
        """``∀x ∈ S: P(x)``, ``∃y ∀x [...]``: the bound names, what they range over, and
        what is said of them."""
        op = self.take().text
        names = [self.atom()]
        while self.is_op(",") and self.toks[self.i + 1].kind == "name":
            self.take()
            names.append(self.atom())
        bound = (
            names[0] if len(names) == 1 else Node("seq", kids=names, ops=[","] * (len(names) - 1))
        )
        if self.tok.kind == "op" and self.tok.text in RELATIONS:
            relation = self.take().text
            bound = Node("rel", kids=[bound, self.add()], ops=[relation])
        if self.is_op(":", ",", "."):
            self.take()
        if self.tok.kind == "end" or self.is_op(")", "]", "}", ",", ";"):
            return Node("quant", op, [bound, Node("none")])
        return Node("quant", op, [bound, self.rel()])

    def big(self) -> Node:
        name = self.take().text
        sub = sup = Node("none")
        self.bounds += 1
        if self.is_op("_"):
            self.take()
            sub = self.sub_atom()
        if self.is_op("^"):
            self.take()
            sup = self.sub_atom()
        self.bounds -= 1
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
            if _inverse(base) and self.is_op("(") and not self.tok.spaced:  # f^{-1}(x)
                self.take()
                args = [] if self.is_op(")") else _items(self.seq())
                self.expect(")")
                base = Node("call", kids=[base, *args])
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
        if after.spaced and len(self.toks[self.i - 1].text) == 1 and after.kind == "name":
            return True  # z* x: the critical value times x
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
            if t.text == "[" and close == "]" and len(items) == 1 and items[0].kind == "rel":
                return Node("group", kids=items)  # [(x ∨ y) ∧ ¬z]: brackets that group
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
        if t.text in ("⌊", "⌈"):
            inner = self.add()
            self.expect("⌋" if t.text == "⌊" else "⌉")
            return Node("call", kids=[Node("name", t.text), inner])
        if t.text == "...":
            return Node("etc")
        if t.text == "∇" and self.is_op("_") and not self.tok.spaced:  # ∇_x f, ∇_θ L(θ)
            self.take()
            fn = Node("sub", kids=[Node("name", "∇"), self.sub_atom()])
            return Node("app", kids=[fn, self.power()]) if self.starts_atom() else fn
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


def _inverse(node: Node) -> bool:
    """``f^{-1}``, ``A^-1``: a function's or a matrix's inverse."""
    if node.kind != "pow":
        return False
    base, exponent = node.kids
    return (
        base.kind == "name"
        and (base.text in ("f", "g", "h") or (len(base.text) == 1 and base.text.isupper()))
        and exponent.kind == "neg"
        and exponent.text == "-"
        and exponent.kids[0].kind == "num"
        and exponent.kids[0].text == "1"
    )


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
    def __init__(self, lang: str, *, applies: bool = False, braces: bool = False) -> None:
        self.lang = lang
        self.braces = braces
        """In code a brace opens a block or an initialiser, not a set."""
        self.applies = applies
        """In the lambda calculus a term beside another is applied to it, not multiplied."""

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

    def tail(self, node: Node, end: str = "end", *, box: bool = True) -> str:
        """A part read last in its construct (a root's, an exponent's, a subscript's): a
        compound one is "the quantity ..." and, when more follows, closes with "end of
        quantity", so ``sqrt(a + b)`` and ``sqrt(a) + b`` read apart. ``box`` False boxes
        only a bracketed part, and closes the rest with a pause."""
        said = self(node.kids[0]) if node.kind == "group" else self(node)
        if not node.compound:
            return said
        if not box and node.kind != "group":
            return f"{said},"
        return f"{self.w('quantity')} {said}, {_END}{end}{_END},"

    def _none(self, node: Node) -> str:
        return ""

    def _num(self, node: Node) -> str:
        text = node.text.replace("_", "")
        if text.endswith("%"):
            return f"{self._num(Node('num', text[:-1]))} {self.w('percent')}"
        text = text.replace(COMMA, ".")
        m = re.fullmatch(r"([\d.]+)[eE]([-+]?)(\d+)", text)
        if m:
            sign = f"{self.w('-')} " if m.group(2) == "-" else ""
            power = f"{self.w('times10')} {sign}{int(m.group(3))}"
            if m.group(1) == "1":
                return power[power.index("10") :]  # 1e-6: ten to the power minus six
            return f"{self._decimal(m.group(1))} {power}"
        return self._decimal(text)

    def _decimal(self, text: str) -> str:
        """``1.5``: in Spanish "1 punto 5", which a voice never reads as one thousand five
        hundred."""
        if text.startswith("."):
            return f"{self.w('point')} {text[1:]}"
        if self.lang == "es" and re.fullmatch(r"\d+\.\d+", text):
            return text.replace(".", f" {self.w('point')} ")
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
        logic = any(op in ("∧", "∨") for op in node.ops)  # (x ∨ y) ∧ z: the quantity x or y
        read = self.factor if logic else self
        out = [read(node.kids[0])] if node.kids[0].kind != "none" else []
        for op, kid in zip(node.ops, node.kids[1:], strict=True):
            if not out and op in BARE:
                out.append(_pick(BARE[op], self.lang))
            else:
                out.append(self.w(op))
            if kid.kind != "none":
                out.append(read(kid))
        return " ".join(out)

    def _add(self, node: Node) -> str:
        out = [self.factor(node.kids[0])]
        for op, kid in zip(node.ops, node.kids[1:], strict=True):
            out += [self.w(op), self.factor(kid)]  # a - (b - c): minus the quantity b - c
        return " ".join(out)

    def _neg(self, node: Node) -> str:
        return f"{self.w(node.text)} {self.factor(node.kids[0])}"

    def _quant(self, node: Node) -> str:
        """``∀x ∈ S: P(x)``: for all x in S, P of x."""
        bound, body = node.kids
        if bound.kind == "rel" and bound.ops == ["∈"]:
            said = f"{self(bound.kids[0])} {self.w('∈q')} {self(bound.kids[1])}"
        else:
            said = self(bound)
        if body.kind == "none":
            return f"{self.w(node.text)} {said}"
        return f"{self.w(node.text)} {said}, {self(body)}"

    def _mul(self, node: Node) -> str:
        kids, ops = node.kids, node.ops
        if len(kids) == 2 and ops == ["/"] and kids[0].kind == kids[1].kind == "num":
            known = FRACTIONS.get((kids[0].text, kids[1].text))
            if known:
                return _pick(known, self.lang)
        code = any(k.kind == "name" and k.text in CODE_WORDS for k in kids)  # if (a < b)
        beside = self.w("applied") if self.applies else self.w("*")
        out = [self.factor(kids[0]) if len(kids) > 1 else self(kids[0])]
        for k, (op, kid) in enumerate(zip(ops, kids[1:], strict=True)):
            last = k == len(ops) - 1
            said = self.factor(kid) if _is_group(kid) or not last else self.tail(kid, box=False)
            if op == "/" and kid.kind == "group" and kid.kids[0].kind == "mul":
                out += [self.w(op), f"{self.w('quantity')} {self(kid.kids[0])},"]
            elif op:
                out += [self.w(op), said]
            elif kid.kind == "name" and _is_differential(kid.text):
                out.append(said)  # the dx of an integral
            elif self.applies and kid.kind == "group":
                out += [beside, said]
            elif _is_group(kid) or _is_group(kids[k]) or said.startswith(ARTICLED):
                out += [said] if code else [beside, said]
            else:
                out.append(said)
        return " ".join(out)

    def _pow(self, node: Node) -> str:
        base, exponent = node.kids
        said = self.factor(base)
        if base.kind == "group" and base.kids[0].kind == "app":  # (log n)^2, not log n^2
            said = f"{self.w('quantity')} {said},"
        if _inverse(node):
            return f"{said} {self.w('inverse')}"
        if exponent.kind == "num" and exponent.text == "2":
            return f"{said} {self.w('squared')}"
        if exponent.kind == "num" and exponent.text == "3":
            return f"{said} {self.w('cubed')}"
        if exponent.kind == "name" and exponent.text == "T":
            return f"{said} {self.w('transpose')}"
        return f"{said} {self.w('power')} {self.tail(exponent, 'end-pow')}"

    def _sub(self, node: Node) -> str:
        base, sub = node.kids
        if base.kind == "name" and base.text == "log":
            return self.w("log-base").format(b=self(sub))
        if base.kind == "name" and base.text in ("∇", "grad"):
            return self.w("grad-wrt").format(x=self(sub))
        said = self(base)
        if sub.kind == "name" and (
            sub.text in WORD_SUBSCRIPTS
            or (len(sub.text) > 1 and sub.text.isalpha() and sub.text not in GREEK_NAMES)
        ):
            if self.lang == "es" and sub.text in WORD_SUBSCRIPTS_ES:
                return f"{said} {WORD_SUBSCRIPTS_ES[sub.text]}"
            return f"{said} {speak_name(sub.text, self.lang)}"
        return f"{said} {self.w('sub')} {self.tail(sub, 'end-sub')}"

    def _prime(self, node: Node) -> str:
        count = int(node.text)
        if count > 3:
            raise _Unsaid("more than three primes")
        return f"{self.factor(node.kids[0])} {self.w(f'prime{count}')}"

    def _fact(self, node: Node) -> str:
        return f"{self.factor(node.kids[0])} {self.w('factorial')}"

    def _call(self, node: Node) -> str:
        fn, args = node.kids[0], node.kids[1:]
        said = ", ".join([*(self(a) for a in args[:-1]), *(self.tail(a) for a in args[-1:])])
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
        if base.kind == "name" and base.text in EXPECTATION and len(args) == 1:
            return f"{_pick(EXPECTATION[base.text], self.lang)} {self.tail(args[0])}"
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
        if brackets == "[]" and len(items) == 2 and not _descending(items):
            return self.w("interval").format(a=said[0], b=said[1])
        if brackets == "[]":
            return f"{self.w('list')} {', '.join(said)}"
        return f"{self.w('pair' if len(items) == 2 else 'tuple')} {', '.join(said)}"

    def _set(self, node: Node) -> str:
        if not node.kids:
            return self.w("braces" if self.braces else "empty-set")
        first = node.kids[0]
        named = len(node.kids) == 1 and first.kind == "name" and "." in first.text  # {case.d}
        if self.braces or named:
            return f"{self.w('braces')} {', '.join(self(i) for i in node.kids)}"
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
        of = f" {self.w('of')} {self.tail(body, box=False)}" if body.kind != "none" else ""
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


_END = "\ue010"
"""Marks "end of quantity" in a reading; dropped where the formula ends."""


def _descending(items: list[Node]) -> bool:
    """``[3, 1]`` is a list, not an interval."""
    if not all(i.kind == "num" for i in items):
        return False
    try:
        return float(items[0].text.replace("_", "")) >= float(items[1].text.replace("_", ""))
    except ValueError:
        return False


def _ends(text: str, lang: str) -> str:
    """The "end of quantity" marks in words, but none where the formula ends."""
    text = re.sub(rf"[\s,]*(?:{_END}[^{_END}]*{_END}[\s,]*)+$", "", text)
    return re.sub(rf"{_END}([^{_END}]*){_END}", lambda m: word(m.group(1), lang), text)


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
    if "<" in text:
        return _say_type(text, lang)
    dunder = re.fullmatch(r"__(\w+?)__", text)
    if dunder:
        return word("dunder", lang).format(name=speak_name(dunder.group(1), lang))
    if text.startswith("_") and text.strip("_"):
        return speak_name(text.lstrip("_"), lang)  # _private, __builtin_ctz: by their words
    if text in GREEK:
        name = GREEK[text]
        return GREEK_ES.get(name, name) if lang == "es" else name
    if text.lower() in GREEK.values() and lang == "es":
        return GREEK_ES.get(text.lower(), text)
    if "." in text:
        return f" {word('dot', lang)} ".join(speak_name(p, lang) for p in text.split("."))
    if text.startswith("∂") and len(text) > 1:
        return f"{word('partial', lang)} {speak_name(text[1:], lang)}"
    if re.fullmatch(r"d[a-zA-Z]", text) or (
        text[:1] == "d" and (text[1:] in GREEK or text[1:] in GREEK_NAMES)
    ):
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
    return not any(w in NAMES or w in BIG or w in LOGS for w in words)


LOGS = frozenset({"log", "ln", "lg", "log2", "log10"})
"""``n log n`` is read by the rules, as ``O(n log n)`` is: the same words in both."""


def say(formula: str, lang: str, *, partial: bool = False, marked: bool = False) -> Said:
    """Read ``formula`` in ``lang``. ``partial`` accepts a relation with nothing on its right
    (``Φ =`` before prose goes on). ``marked`` says its signs are already the ones meant."""
    text = formula.strip()
    if text.endswith(".") and not text.endswith("..."):
        text = text[:-1].rstrip()
    if not text:
        return Said("", True)
    if lang not in LANGS:
        return Said(text, False, f"no rules for the language {lang!r}")
    text = re.sub(r"\)-(?=[A-Za-z]{2,}\b)", ") ", text)  # O(n)-time: O(n) time
    if template := TEMPLATE.fullmatch(text):
        parts = [say(p, lang).text for p in template.group(1).split("|")]
        return Said(f"{word('template', lang)} {', '.join(parts)}", True)
    if _plain(text):
        return Said(re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text), True)
    lone = _ALIASES.get(text, text)
    if lone in _W and lone in RELATIONS | ADDITIVE | MULTIPLICATIVE:
        if partial and lone in RELATIONS:  # prose: `a` = `b`
            return Said(word(lone, lang), True)
        return Said(_pick(LONE.get(lone, BARE.get(lone, _W[lone])), lang), True)
    if not marked and (signed := _signs(text, lang)) != text:
        said = say(signed, lang, partial=partial, marked=True)
        return said if said.confident else say(text, lang, partial=partial, marked=True)
    text = ONE_SIDED.sub(lambda m: f"->{m.group(2)} {m.group(1)}", text)
    if (FILE_NAME.search(text) and not FIELDS.fullmatch(text)) or "://" in text:
        return Said(_fallback(text, lang), False, "a file name or a URL")
    if not partial and _wordy(EVENT.sub("P", text)) and formulas(text) != [(0, len(text))]:
        return _as_prose(text, lang)  # K_n has (n-1)!/2: words around formulas
    if CODE.fullmatch(text):
        return Said(_coded(text, lang), True)
    if PATH.fullmatch(text):
        return Said(_path(text, lang), True)
    if not partial and (path := _with_paths(text, lang)) is not None:
        return Said(path, True)
    sharp = SHARP.sub(r"\1 sharp", text)
    if sharp != text:
        inner = say(sharp, lang, partial=partial)
        return inner if inner.confident else Said(sharp, SHARP.fullmatch(text) is not None)
    if TILDED.fullmatch(text) and not _mathword(text[1:]):
        return Said(f"{_pick(TILDE, lang)} {text[1:]}", True)
    text = _thousands_grouped(ACCENTED.sub(_accent, text))
    if lang == "es":
        text = _decimal_commas(text)
    applies = re.search(r"λ[a-z]\.", text) is not None
    try:
        tree = _Parser(tokens(text), partial).parse()
        return Said(
            _contract(
                _tidy(
                    _ends(
                        _Speaker(
                            lang, applies=applies, braces=CODE_BRACES.search(text) is not None
                        )(tree),
                        lang,
                    )
                ),
                lang,
            )
            .replace(WITHOUT, "sin")
            .replace(OF, "de"),
            True,
        )
    except _Unsaid as exc:
        return Said(_fallback(_unsigned(text), lang), False, str(exc))
    except (IndexError, KeyError, ValueError, AttributeError) as exc:
        return Said(_fallback(_unsigned(text), lang), False, f"no rule: {exc}")


CODE = re.compile(r"(?<![\w.\-/])[A-Z](?:\d{4}|\d[0-9A-Z]\.[0-9A-Z]{1,4})(?![\w\-/]|\.\w)")
"""A classification's code, a letter and digits (``J1100``, ``Z00.00``, ``S72.001A``)."""


PATH = re.compile(
    r"(?<![\w/.:~)\]}>*-])/(?=[A-Za-z][A-Za-z0-9])[A-Za-z0-9_.-]*[A-Za-z0-9_]"
    r"(?:/[A-Za-z0-9_.-]*[A-Za-z0-9_])*(?![\w/(=?&*{<])"
)
"""A path from the root (``/cart/checkout``, ``/etc/hosts``), whose slashes a voice skips.
One closed by a slash is not: ``/det/`` may be a transcription."""
SHARP = re.compile(r"(?<![\w#])([CF])#(?![\w#])")
"""``C#``, ``F#``: the languages, "C sharp"; never the ``#`` a map reads as "hash"."""
TEMPLATE = re.compile(r"\{\{\s*([A-Za-z.][^{},;]*?)\s*\}\}")
"""``{{ review.text }}``: a template's place for a value, not a set of a set."""
CODE_BRACES = re.compile(r"\{[^{}]*;|\)\s*\{(?:\s|$)|\b(?:new|with|do|int|double|float|using)\b")
TILDED = re.compile(r"~[A-Za-z]{2,}")
TILDE = ("tilde", "virgulilla")
"""``~all``, ``~ana``: a sign before a name. ``~50`` and ``~n`` are "approximately"."""
SLASH = ("slash", "barra")


_CODE_WORDS = (
    "if elif else while for switch case return in not and or is def class import from as print "
    "assert int float double bool char void auto const let var new await yield catch with "
    "AS IN NOT AND OR CHECK KEY VALUES INTO WHERE HAVING ON SELECT UNIQUE USING OVER"
)
CODE_WORDS = frozenset(_CODE_WORDS.split())
"""Words of a language that a bracket follows and that nothing multiplies."""
PART = r"[A-Za-z0-9_.+{}-]*[A-Za-z0-9_}]"
WORDS_PATH = re.compile(rf"/?{PART}(?:/{PART})+/?|/{PART}/?")


def _is_words_path(token: str) -> bool:
    """Whether a word of a code span is a path or a type (``src/lib``, ``/books/{id}``,
    ``application/json``), not a quotient (``dy/dx``, ``n/2``, ``inf/inf``, ``sin/cos``)."""
    if not WORDS_PATH.fullmatch(token):
        return False
    parts = token.strip("/").split("/")
    if token[0] != "/" and any(
        _mathword(p) or p == "inf" or re.fullmatch(r"[A-Za-z]?\d*|[\d.]+|d[A-Za-z]", p)
        for p in parts[:2]
    ):
        return False
    return re.match(r"[{.]?[A-Za-z][A-Za-z0-9_]", parts[0]) is not None


def _with_paths(text: str, lang: str) -> str | None:
    """A code span of words where one is a path (``GET /orders/7``, ``ls -l src/lib``), its
    slashes said; ``None`` for any other, a formula among them."""
    tokens_ = text.split()
    if re.search(r"[=^<>()*×·≤≥|]|_\{|\s[-+/]\s", text) or not any(map(_is_words_path, tokens_)):
        return None
    return " ".join(
        _path(re.sub(r"[{}]", "", t), lang)
        if _is_words_path(t)
        else (said.text if (said := say(t, lang)).confident else t)
        for t in tokens_
    )


def _path(text: str, lang: str) -> str:
    """A path with its slashes and dots in words."""
    said = text.replace("/", f" {_pick(SLASH, lang)} ").replace(".", f" {word('.', lang)} ")
    return " ".join(said.split())


SCIENTIFIC = re.compile(rf"(?<![\w.,/+-])\d+(?:[.{COMMA}]\d+)?[eE][-+]?\d+(?![\w/]|[.,-]\w)")
"""A number in scientific notation (``4.1e14``) that prose has outside any formula."""


def _coded(prose: str, lang: str) -> str:
    """``prose`` with each code character by character: a voice reads ``J1100`` as a letter
    and a thousand and one hundred."""
    if lang not in LANGS:
        return prose
    dot = word("point", lang)
    prose = SCIENTIFIC.sub(lambda m: _Speaker(lang)(Node("num", m.group(0))), prose)
    prose = _unsigned(re.sub(rf"(\d){COMMA}(?=\d)", rf"\1 {dot} ", prose))
    return CODE.sub(lambda m: " ".join(dot if c == "." else c for c in m.group(0)), prose)


PROSE_WORD = re.compile(r"[a-záéíóúüñ]{3,}[.,;:!?]?")
KNOWN = frozenset(FUNCTIONS) | frozenset(PREFIX) | frozenset(BIG) | frozenset(NAMES)


def _wordy(text: str) -> bool:
    """Whether a span holds a word of prose (``K_n has (n-1)!/2``), not only math."""
    return any(PROSE_WORD.fullmatch(w) and not _mathword(w.rstrip(".,;:!?")) for w in text.split())


def _mathword(word: str) -> bool:
    """``log``, ``theta``, ``dtheta``, ``mod``: a word a formula is written with."""
    return word in KNOWN or word in GREEK_NAMES or word == "mod" or word[1:] in GREEK_NAMES


def _as_prose(text: str, lang: str) -> Said:
    """A span of words with formulas in it, read as prose: sure when every formula is."""
    said, found = say_prose(text, lang)
    unsure = [s.reason or f"no rule for {f!r}" for f, s in found if not s.confident]
    return Said(said, not unsure, unsure[0] if unsure else "")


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
    r"[\^=<>≤≥≈∼¦≠→±×⨯∞∑∫√∇∂∈∉⊆⊂⊇⊃∪∩∀∃¬∧∨⌊⌋⌈⌉≪≫∖{}]|[α-ωΑ-Ωᾱŷ]|(?<!\w)[a-zA-Z][\u0302\u0304]|[a-zA-Z0-9]_[\w{(]|(?<!\w)[a-zA-Z]'(?!(?:s|(?<=[Ii]')(?:m|d|ll|ve))(?![\w'(]))"
    rf"|[{_SUP_CHARS}{_SUB_CHARS}]|\d\(|~(?=\d)|(?<!\w)(?:[a-zA-Z]|\d+)!|\)!"
    r"|^\|{1,2}(?=[^\s|])|(?<=[^\s|])\|{1,2}$|\w·\w"  # |w|, ||x||, a·b; a spaced · is prose
    rf"|(?<![\w.])(?:[a-zA-Z]|{_CALLED})\(|^-\d|\w\*{{1,2}}\w"
    r"|−(?=[\w(])|(?<=[\w)])−|(?:^|(?<=[-−+*/=<>(]))\.\d+(?![\w.])"  # n−1, U+2212; .5
    r"|(?<!\w)[a-zA-Z]\*(?=$|[)\],])"  # w*, the optimum
    r"|(?<!\w)[a-zA-Z]\[|(?<!\w)[a-zA-Z]\w*\[(?!\d+\])[\w+-]+\]"  # x[n], buf[n]; not note[3]
)
"""A word that is certainly a formula, or part of one."""
WEAK = re.compile(
    r"(?:\d+(?:[.,]\d+)?(?:[a-zA-Z]|\s%)?|[a-zA-Z]\d{0,2}|\d+/\d+|log2?|ln|sin|cos|exp|sqrt|lim|sum|mod|"
    r"[-−+*/%&·]|\.\.\.|…|[()]+)"
)
"""A word a formula may hold that prose holds too: a number, one letter, an operator."""
QUOTES = "\"'“”‘’«»"
ARTICLES = frozenset({"a", "A", "I", "y", "o", "e", "u"})
JOINING = frozenset(
    {"±", "∼", "⨯", "=", "==", "+", "*", "×", "<", ">", "<=", ">=", "≤", "≥", "≠", "!=", "≈", ":="}
    | {"−", "+=", "-=", "*=", "->", "→", "∈", "∉", "⊆", "⊂", "∪", "∩", "<<", ">>", "^", "⇒", "=>"}
)
"""Operators that make the words on both sides of them math: ``y = mx + b``,
``alpha + n * beta``; a dash or a slash does not (``input / output``, ``word - here``)."""
IDENT = re.compile(r"[\w(\[][\w.()\[\]/!,']*")
_STOPWORDS = (
    "is are was were be been the an and or of to in on at by for with as it its this that "
    "then than so if when where which while not no yes we you they he she one each every all "
    "es son era la el los las lo un una unos unas y o de del en al por para con que se si "
    "cuando donde como su sus"
)
STOPWORDS = frozenset(_STOPWORDS.split())
LEADS = frozenset({"lim", "log", "ln", "sqrt", "sum", "max", "min", "exp", "sin", "cos", "det"})
"""Words that lead a formula when math follows: ``lim g != 0``."""
LEFTOVER = re.compile(
    r"[\^=<>≤≥≈≠→←⇒⇔±×÷∞∑∏∫√∇∂∈∉⊆⊂⊇⊃∪∩∀∃¬∧∨⌊⌋⌈⌉≪≫∖{}|\\`*~_\u2500-\u257f"
    rf"{_SUP_CHARS}{_SUB_CHARS}]|(?<!\S)\+(?!\S)|&(?:[a-zA-Z]+|#\d+);"
)
"""A symbol prose should not hold once its formulas are read: one left is unsaid."""


def formulas(prose: str) -> list[tuple[int, int]]:
    """Where the formulas in ``prose`` are: runs of words that are math, one of them certainly
    so (``Φ = 2n - c``, ``x^p``, ``O(1)``) or an operator between two (``n - 1``); a word
    next to an operator such as ``=`` or ``+`` is math too (``y = mx + b``). The words around
    them are prose. A run ends with its sentence."""
    words = [
        (m.start(), m.end(), m.group(0))
        for m in re.finditer(r"(?:[^\s)]|\)(?!-[A-Za-z]{2}))+\)?|\S+", prose)
    ]  # O(n)-time: the formula, then "-time"
    for m in EVENT.finditer(prose):
        inside = [k for k, (a, b, _) in enumerate(words) if a < m.end() and m.start() < b]
        a, b = words[inside[0]][0], words[inside[-1]][1]
        words[inside[0] : inside[-1] + 1] = [(a, b, prose[a:b])]
    for k in range(len(words) - 1, 0, -1):  # "0.4 %" is one word, a quantity
        (a, b, number), (_, end, sign) = words[k - 1], words[k]
        if sign[0] == "%" and number[-1].isdigit() and _is_percent(prose, b, prose=True):
            words[k - 1 : k + 1] = [(a, end, prose[a:end])]
    kinds = [_kind(w) for _, _, w in words]
    for k, (_, _, w) in enumerate(words):
        if kinds[k] or not _ident(w):
            continue
        if _mathword(_core(w)) and "·" in [n for _, _, n in words[max(0, k - 1) : k + 2]]:
            kinds[k] = "weak"  # eta · 25
        before = k > 0 and words[k - 1][2] in JOINING
        after = k + 1 < len(words) and words[k + 1][2] in JOINING and w[-1] not in ".,;:!?"
        if before or after:
            kinds[k] = "weak"
    runs: list[tuple[int, int]] = []
    k = floor = 0
    while k < len(words):
        if kinds[k] == "":
            k += 1
            continue
        j = k
        while j < len(words) and kinds[j]:
            j += 1
            if _ends_sentence(words[j - 1][2]):
                break
        a, b = k, j
        while a < b and kinds[a] != "strong" and not _joined(words, kinds, a, a, b):
            a += 1
        while a < b and kinds[b - 1] != "strong" and not _joined(words, kinds, b - 1, a, b):
            if _depth(words[a : b - 1]) > 0:
                break  # O(n log 100): the bracket closes the formula
            b -= 1
        while k < a < b and _depth(words[a:b]) < 0:
            a -= 1  # [a, a + h] = ...: the bracket opens the formula
        if a < b and _depth(words[a:b]) < 0:
            a = _opening(words, a, b, floor)
        if any(kinds[n] == "strong" or _is_op(words[n][2]) for n in range(a, b)):
            start, end = _trim(prose, words[a][0], words[b - 1][1])
            if end > start and not RANGE.fullmatch(prose[start:end]):
                runs.append((start, end))
                floor = b
        k = j
    return runs


RANGE = re.compile(r"\.\d+ [-–] \.\d+|\d+(?:[.,]\d+)?(?: ?%)? [-–] \d+(?:[.,]\d+)? ?%")
"""``.128 - .191``, ``5 % - 10 %``: from one to the other, not a subtraction."""


def _opening(words: list[tuple[int, int, str]], a: int, b: int, floor: int) -> int:
    """Where the call that a run closes starts, up to four words before it: ``Cov(X, Y) =``,
    with the formula going on after it (``send(pid, keys=True)`` is code, left as written).
    The run's own start when what is between is prose, or nothing opens it."""
    for n in range(a - 1, max(floor, a - 4) - 1, -1):
        word = words[n][2]
        if _depth(words[n:b]) >= 0:
            goes_on = any(_depth(words[n:m]) == 0 for m in range(n + 1, b))
            return n if goes_on and re.match(r"[(\[]*\w+[(\[]", word) else a
        if not _ident(word):
            return a
    return a


def _ident(text: str) -> bool:
    """A word that may be a quantity's name: ``mx``, ``beta``, ``(1/n)``, ``total``."""
    core = _core(text).rstrip(")")
    return (
        bool(core)
        and IDENT.fullmatch(core) is not None
        and core.lower() not in STOPWORDS
        and len(core) <= 30
    )


def _depth(run: list[tuple[int, int, str]]) -> int:
    text = " ".join(w for _, _, w in run)
    return text.count("(") + text.count("[") - text.count(")") - text.count("]")


def _is_op(text: str) -> bool:
    return _core(text) in ("+", "-", "−", "*", "/", "%", "·")


def _core(text: str) -> str:
    if text.strip(QUOTES + "(),") in ("...", "…"):
        return "..."
    core = text.strip(QUOTES).rstrip(".,;:?")
    if not FACTORIAL.search(core):
        core = core.rstrip(".,;:!?")
    return core.strip(QUOTES).lstrip("([")


FACTORIAL = re.compile(r"(?:(?<![^\W\d_])[a-zA-Z]|\d|\))!\)*$")
"""``n!``, ``7!``, ``(n-1)!``: a factorial, not an exclamation."""


def _ends_sentence(text: str) -> bool:
    if text.endswith("...") or FACTORIAL.search(text.rstrip(".,;:?")) and text[-1] in "!)":
        return False
    return text[-1] in ".;:!?"


def _kind(text: str) -> str:
    core = _core(text)
    if not core:
        return ""
    if STRONG.search(core) and not re.fullmatch(r"[^\W\d_]+['’][^\W\d_]+", core):
        return "strong"
    if core in ARTICLES:
        return "article"
    if WEAK.fullmatch(core.rstrip(")]")):
        return "weak"
    return ""


def _joined(words: list[tuple[int, int, str]], kinds: list[str], k: int, a: int, b: int) -> bool:
    """A word that may be prose stays in a formula (``words[a:b]``) when an operator or a
    strong word is next to it, and an operator when math is on both sides of it; ``lim``
    and ``log`` lead the math after them."""
    if _is_op(words[k][2]):
        return a < k < b - 1
    if _core(words[k][2]) in LEADS and k + 1 < b and kinds[k + 1] in ("weak", "strong"):
        return True
    return any(a <= n < b and (_is_op(words[n][2]) or kinds[n] == "strong") for n in (k - 1, k + 1))


def _trim(prose: str, start: int, end: int) -> tuple[int, int]:
    """Without the sentence's punctuation, its quotes and the brackets that are prose's, not
    the formula's."""
    edge = ".,;:!?" + QUOTES
    while True:
        while (
            end > start
            and prose[end - 1] in edge
            and not prose[start:end].endswith("...")
            and not (prose[end - 1] == "!" and FACTORIAL.search(prose[start:end]))
        ):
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


CONJUNCTION = re.compile(r"(?<![^\s])[yoa](?=\s+[(\[])")
"""Spanish "y", "o" or "a" before a bracket: ``O(n) y (n - 1)`` is two formulas joined, and
``de (3, 1) a (0, 2)`` from one to the other, never a letter times a bracket."""


def _conjoined(prose: str, start: int, end: int) -> list[tuple[int, int]]:
    """A Spanish formula split at each conjunction before a bracket. A "y" an operator comes
    before (``p - y (…)``), or one inside a bracket, is the variable."""
    out: list[tuple[int, int]] = []
    at = start
    for m in CONJUNCTION.finditer(prose, start, end):
        before = prose[at : m.start()].rstrip()
        if before.count("(") + before.count("[") != before.count(")") + before.count("]"):
            continue
        if before and before[-1] in "-−+*/=<>≤≥≈^·×":
            continue
        if before:
            out.append(_trim(prose, at, at + len(before)))
        at = m.end() + len(prose[m.end() :]) - len(prose[m.end() :].lstrip())
    return [*out, _trim(prose, at, end)]


def _written(key: str, prose: str, bare: str) -> str:
    """The pattern ``key`` is found by in ``prose``: itself; or, for a formula written in the
    map without some of the underscores and stars its text has (``‖x‖2 ≤ 1`` for
    ``‖x‖_2 ≤ 1``), itself with them."""
    if bare == prose or key in prose or not re.search(r"[^\w\s.,;:'’*-]", key):
        return re.escape(key)
    plain = re.sub(r"[_*]", "", key)
    return "[_*]*".join(re.escape(c) for c in plain) if plain in bare else re.escape(key)


def _known(prose: str, words: Mapping[str, str]) -> list[tuple[int, int, str]]:
    """Where the map's keys are in ``prose``, as written, longest first, each a whole
    word or words, with the key."""
    taken: list[tuple[int, int, str]] = []
    bare = re.sub(r"[_*]", "", prose)
    for key in sorted(words, key=len, reverse=True):
        for m in re.finditer(_written(key, prose, bare), prose):
            a, b = m.span()
            if (a and _wordish(prose[a - 1]) and _wordish(key[0])) or (
                b < len(prose) and _wordish(prose[b]) and _wordish(key[-1])
            ):
                continue
            if a and _wordish(prose[a - 1]) and re.match(r"/\w\w", key):
                continue  # the /bin of venv/bin: not a path from the root
            if _inside_number(prose, a, b):
                continue
            if not any(a < y and x < b for x, y, _ in taken):
                taken.append((a, b, key))
    return taken


def _inside_number(prose: str, a: int, b: int) -> bool:
    """Whether ``prose[a:b]`` starts or ends inside a longer decimal: ``.5`` in ``0.5``,
    ``x = 0`` in ``x = 0.5``."""
    if prose[a] == "." and prose[a + 1 : a + 2].isdigit() and prose[a - 1 : a].isdigit():
        return True
    if prose[a].isdigit() and re.search(r"\d\.$", prose[max(0, a - 2) : a]):
        return True
    return prose[b - 1].isdigit() and re.match(r"\.\d", prose[b : b + 2]) is not None


def _wordish(c: str) -> bool:
    return c.isalnum() or c == "_"


IPA_ONLY = (
    "ɐɑɒæɓʙβɔɕçɗɖðʤəɘɚɛɜɝɞɟʄɡɠɢʛɦɧħɥʜɨɪʝɭɬɫɮʟɱɯɰŋɳɲɴøɵɸ"
    "θœɶʘɹɺɾɻʀʁɽʂʃʈʧʉʊʋⱱʌɣɤʍχʎʏʑʐʒʔʡʕʢǀǁǂǃˈˌːˑʼʴʰʱʲʷˠˤ˞‿"
)
"""Letters and marks only the International Phonetic Alphabet uses: one of them makes a
``/…/`` span a transcription."""
IPA_SPAN = re.compile(
    rf"\s?/(?=[^/\n]*[{IPA_ONLY}])[a-zA-Z0-9.{{}}\s{IPA_ONLY}\u0300-\u036f]{{1,80}}/(?![\w/])"
)
"""A pronunciation between slashes (``/aɪ dəʊnt nəʊ/``, or an exercise's with its gaps
numbered, ``/kɑː{{1}}/``), with the space before it. One of plain letters only (``/t/``,
``and/or``, a path) is not one."""


def without_ipa(prose: str, words: Mapping[str, str] | None = None) -> str:
    """``prose`` without its IPA transcriptions, which a voice would read letter by letter;
    the word they transcribe stays. One the spoken map has a key for is kept, for the map to
    read. A parenthesis that holds one goes whole (``(American /oʊ/ for /əʊ/)``), and the
    places a removed one leaves in a list (``forms: /a/, /b/ and /c/.``) go with it."""
    words = words or {}

    def gone(m: re.Match[str]) -> str:
        return m.group(0) if m.group(0).strip() in words else ""

    if not IPA_SPAN.search(prose):
        return prose
    out = re.sub(
        r"\s?\([^()\n]*\)",
        lambda m: (
            ""
            if IPA_SPAN.search(m.group(0)) and not any(k in m.group(0) for k in words)
            else m.group(0)
        ),
        prose,
    )
    out = IPA_SPAN.sub(gone, out)
    tidy = (
        (r"\s*,(?=\s*[,.;:!?)])", ""),  # a comma before other punctuation
        (r"\s+(?:and|or|y|o)(?=\s*[,.;:!?)])", ""),  # a conjunction left with nothing after it
        (r"\s*[:;,](?=\s*[.!?])", ""),  # "forms:." is "forms."
        (r"\(\s*\)", ""),
        (r"\s+([,.;:!?)])", r"\1"),
        (r"[ \t]{2,}", " "),
    )
    while True:
        before = out
        for pattern, by in tidy:
            out = re.sub(pattern, by, out)
        if out == before:
            return out


_ASKING = (
    "a an the and or but nor of to in on at by for with from as like is are was were be "
    "between not say than into el la los las un una y e o u ni de del al en por para con "
    "como es son era entre no que sin se dice suena sounds becomes"
)
_FUNCTION_WORDS = frozenset(_ASKING.split())
_CHAIN = re.compile(rf"(?:{IPA_SPAN.pattern}(?:\s*,)?(?:\s+(?:and|or|y|o|e|u)(?=\s*/))?)+")


def broken_by_ipa(prose: str, words: Mapping[str, str] | None = None) -> list[str]:
    """The places where :func:`without_ipa` takes a word its sentence needs: a transcription
    that is no word's gloss (``cat /kæt/``) but the sentence's own noun, first in it
    (``/ɪ/ is short``), after a word that asks for one (``is /ʃiːp/``) or joined to another
    before more words (``Short /ɪ/ and /ʊ/ have no mark``). A guess for a writer to look
    at: each as written, with the words beside it."""
    if not IPA_SPAN.search(prose):
        return []
    if words:
        prose = re.sub("|".join(re.escape(k) for k in sorted(words, key=len)[::-1]), "x", prose)
    prose = re.sub(
        r"\([^()\n]*\)", lambda m: " " if IPA_SPAN.search(m.group(0)) else m.group(0), prose
    )  # a parenthesis goes whole
    out: list[str] = []
    for m in _CHAIN.finditer(prose):
        head = re.search(r"(\S+)\s*$", prose[: m.start()])
        tail = re.match(r"\s*([^\W\d_][\w'’-]*)", prose[m.end() :])
        first = head is None or head.group(1)[-1] in ".!?;:"
        asks = head is not None and head.group(1).strip(QUOTES + "(¿¡").lower() in _FUNCTION_WORDS
        joined = len(IPA_SPAN.findall(m.group(0))) > 1
        if asks or (tail and (first or joined)):
            near = [
                head.group(1) if head else "",
                m.group(0).strip(),
                tail.group(1) if tail else "",
            ]
            out.append(" ".join(n for n in near if n))
    return out


def say_prose(
    prose: str, lang: str, words: Mapping[str, str] | None = None
) -> tuple[str, list[tuple[str, Said]]]:
    """``prose`` with each formula in words, and every formula read with its reading. Text
    the book's spoken map (``words``) has a key for is read its way, wherever it is in the
    prose; a symbol left once the formulas are read is listed as not said with confidence.
    An IPA transcription between slashes is not read (:func:`without_ipa`)."""
    words = words or {}
    prose = without_ipa(prose, words)
    signed = _signs(prose, lang) if lang in LANGS else prose  # as long as the prose
    while True:  # a sign that leaves its formula unread is read as it was written
        text, found, failed = _say_signed(prose, signed, lang, words)
        before = signed
        for a, b in failed:
            signed = signed[:a] + prose[a:b] + signed[b:]
        if signed == before:
            return text, found


def _say_signed(
    prose: str, signed: str, lang: str, words: Mapping[str, str]
) -> tuple[str, list[tuple[str, Said]], list[tuple[int, int]]]:
    """:func:`say_prose` of ``prose`` with its signs marked in ``signed``, and where the
    formulas are that it could not read."""
    if lang in LANGS:  # a path is read whole, before a shorter key inside it
        own = {m: _path(m, lang) for m in PATH.findall(prose)}
        own |= {m.group(0): f"{m.group(1)} sharp" for m in SHARP.finditer(prose)}
        own |= {m.group(0): say(m.group(0), lang).text for m in TEMPLATE.finditer(prose)}
        words = {**own, **words}
    known = _known(prose, words)
    text = _decimal_commas(signed) if lang == "es" else signed  # and so is this
    every = [
        (a, b)
        for run in formulas(signed)
        for a, b in (
            _conjoined(prose, *run) if lang == "es" and prose[slice(*run)] not in words else [run]
        )
    ]
    runs = [
        (a, b)
        for a, b in every
        if prose[a:b] in words or not any(x < b and a < y for x, y, _ in known)
    ]
    known = [
        (x, y, key)
        for x, y, key in known
        if not any(a < y and x < b and not (x <= a and b <= y) for a, b in runs)
    ]
    runs = [r for r in runs if not any(x <= r[0] and r[1] <= y for x, y, _ in known)]
    beside = {
        piece: said
        for run in every
        if run not in runs
        for piece in _around(prose, *run, known)
        if _certain(text[slice(*piece)]) and (said := _between(text[slice(*piece)], lang)).confident
    }
    spans = sorted(known + [(a, b, "") for a, b in [*runs, *beside]])
    out: list[str] = []
    found: list[tuple[str, Said]] = []
    failed: list[tuple[int, int]] = []
    last = 0
    for start, end, key in spans:
        formula = prose[start:end]
        if key or formula in words:
            said = Said(words[key or formula], True)
            if prose[start - 1 : start] == "=" and PATH.fullmatch(formula):
                said = Said(f" {said.text}", True)  # PWD=/home/ana: "equals slash home…"
        elif (start, end) in beside:
            said = beside[start, end]
        else:
            said = say(text[start:end], lang, partial=True, marked=True)
            if re.fullmatch(r"\([^()]*\)", formula) and re.search(r"\d\s$", prose[last:start]):
                said = Said(f"({said.text})", said.confident, said.reason)  # 2.00 (0.025 × 80)
        found.append((formula, said))
        if not said.confident:
            failed.append((start, end))
        if last and prose[last:start].strip() == "·" and lang in LANGS:
            out += [f" {word('*', lang)} ", said.text]  # a product of two formulas
            last = end
            continue
        out += [_coded(_minus(text[last:start], lang), lang), said.text]
        _leftover(prose[last:start], found)
        _unread_dot(prose, last, start, bool(last), True, found)
        last = end
    out.append(_coded(_minus(text[last:], lang), lang))
    _leftover(prose[last:], found)
    _unread_dot(prose, last, len(prose), bool(last), False, found)
    failed += [
        (m.start(), m.end())
        for m in re.finditer("¦", signed)
        if not any(a <= m.start() < b for a, b, _ in spans)
    ]
    return "".join(out), found, failed


def _around(
    prose: str, start: int, end: int, known: list[tuple[int, int, str]]
) -> list[tuple[int, int]]:
    """What a formula has beside the parts of it the map says, without the spaces."""
    out: list[tuple[int, int]] = []
    at = start
    for x, y, _ in [*sorted(k for k in known if k[0] < end and start < k[1]), (end, end, "")]:
        piece = prose[at : max(at, x)]
        if piece.strip():
            a = at + len(piece) - len(piece.lstrip())
            out.append((a, a + len(piece.strip())))
        at = max(at, y)
    return out


def _certain(text: str) -> bool:
    """Whether a piece beside mapped words is math for sure (``≤ e^ε``, ``26 · 26 ·``), not
    the words a map reads the operators of (``was/were`` in ``was/were + participle``)."""
    words = text.split()
    return any(_kind(w) == "strong" for w in words) or ("·" in words and all(map(_kind, words)))


def _between(text: str, lang: str) -> Said:
    """A piece of a formula beside one the map says: its operators at either end by their
    words, the rest by the rules (``≤ e^ε ·``)."""
    ends = ADDITIVE | MULTIPLICATIVE
    parts = text.split()
    lead = [parts.pop(0)] if parts and _ALIASES.get(parts[0], parts[0]) in ends else []
    trail = [parts.pop()] if parts and _ALIASES.get(parts[-1], parts[-1]) in ends else []
    rest = say(" ".join(parts), lang, partial=True)
    if lang not in LANGS:
        return Said(text, False)
    said = [word(_ALIASES.get(op, op), lang) for op in lead]
    said += [rest.text] if rest.text else []
    said += [word(_ALIASES.get(op, op), lang) for op in trail]
    return Said(" ".join(said), rest.confident, rest.reason)


def _minus(prose: str, lang: str) -> str:
    """A ``−`` (U+2212) between words, not math on both sides, is still a minus: no other
    sign is written with it, and a voice skips it."""
    if "−" not in prose or lang not in LANGS:
        return prose
    return re.sub(r"\s*−\s*", f" {word('-', lang)} ", prose)


def _unread_dot(
    prose: str, start: int, end: int, after: bool, before: bool, found: list[tuple[str, Said]]
) -> None:
    """A spaced ``·`` beside a formula that is not math on its other side (``x^2 · area``)
    is a product or a separator, and a voice says neither: not said. Between words of prose
    it is a separator."""
    piece = prose[start:end]
    if (after and re.match(r"\s*·\s", piece)) or (before and re.search(r"\s·\s*$", piece)):
        found.append(("·", Said("·", False, "a dot beside a formula: a product or a separator")))


def _leftover(prose: str, found: list[tuple[str, Said]]) -> None:
    """Each word of ``prose`` that still holds a symbol, as not said."""
    for m in re.finditer(r"\S+", prose):
        text = m.group(0)
        symbol = LEFTOVER.search(f" {text} " if text == "+" else text)
        if symbol:
            why = f"a symbol left in prose: {symbol.group(0).strip()!r}"
            found.append((text, Said(text, False, why)))
