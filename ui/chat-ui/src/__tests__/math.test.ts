import { formulaChunks, isFormula, isFormulaCode, isProseWord, parsePlain, parseTex, spokenTypeset, toText, typeset, typesetCode, typesetParts, type MathNode } from "../math";
import { parseBlocks, parseInline, plainText, spokenText, type Inline } from "../markdown";

const plain = (s: string) => toText(parsePlain(s));
const tex = (s: string) => toText(parseTex(s));

describe("formulas in TeX, as a model writes them", () => {
  it.each([
    ["\\frac{-b \\pm \\sqrt{b^2-4ac}}{2a}", "(−b ± √(b²−4ac))/(2a)"],
    ["\\sum_{i=1}^{n} x_i^2", "∑ᵢ₌₁ⁿ xᵢ²"],
    ["\\hat{y} = \\theta^\\top x", "ŷ = θ^⊤ x"],
    ["\\mathbb{E}[X] \\leq \\infty", "𝔼[X] ≤ ∞"],
    ["\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}", "(1, 2; 3, 4)"],
    ["f'(x)", "f′(x)"],
  ])("%s", (source, shown) => expect(tex(source)).toBe(shown));

  it("ends on anything", () => {
    for (const broken of ["\\frac", "}{", "{", "\\", "x^", "\\begin{matrix}", "\\sqrt[3", "^^", "\\left("]) expect(typeof tex(broken)).toBe("string");
  });
});

describe("the courses' plain formulas", () => {
  it.each([
    ["x_(n+1) = x_n - f(x_n) / f'(x_n)", "xₙ₊₁ = xₙ − f(xₙ)/f′(xₙ)"],
    ["SE(x_bar) = sigma / sqrt(n)", "SE(x̄) = σ/√n"],
    ["about k^2 / (2m)", "about k²/(2m)"],
    ["L-smooth: eta = 1/L", "L-smooth: η = 1/L"],
    ["`log_loss(y_true)`", "log_loss(y_true)"],
    ["e^w_j", "e^(wⱼ)"],
  ])("%s", (source, shown) => expect(plain(source)).toBe(shown));

  const fractions = (n: MathNode): number =>
    n.kind === "fraction" ? 1 + fractions(n.over) + fractions(n.under)
    : n.kind === "row" ? n.items.reduce((a, b) => a + fractions(b), 0)
    : n.kind === "group" || n.kind === "root" ? fractions(n.of)
    : n.kind === "script" ? fractions(n.base) : 0;

  it("stacks a fraction only where the line says one thing", () => {
    expect(fractions(parsePlain("(a + b)/(c + d)"))).toBe(1);
    expect(fractions(parsePlain("1/2n"))).toBe(0); // 1/(2n) or n/2: the writer's to say
    expect(fractions(parsePlain("a a^T / (a^T a)"))).toBe(0); // the line would sit under a^T alone
  });

  it("tells a formula from a pattern of words and from a program", () => {
    expect(isFormula("z = (x - mu) / sigma^2")).toBe(true);
    for (const words of ["subject + am/is/are + verb-ing", "There + be (is/was) + noun", "by + day/time (= no later than)", "while (lo < hi) { mid = 2; }"]) expect(isFormula(words)).toBe(false);
  });
});

describe("formulas inside a sentence", () => {
  it("raises and lowers what has raised and lowered letters, and nothing else", () => {
    expect(typeset("x^2 + a_(n+1) <= 10^-3 -> sqrt(n)")).toBe("x² + aₙ₊₁ ≤ 10⁻³ → √(n)");
    expect(typeset("e^(-x^2/2)")).toBe("e^(-x^2/2)");
    expect(typeset("x_bar +- z, sum_(n=0)^inf a_n")).toBe("x\u0304 ± z, ∑ₙ₌₀^∞ aₙ");
    expect(typeset("The limit form compares a_n/b_n: like terms, 1/n^2")).toBe("The limit form compares aₙ/bₙ: like terms, 1/n²");
    expect(typeset("(a_n diverges); then")).toBe("(aₙ diverges); then");
    expect(typeset("2^2^n")).toBe("2^2^n"); // 2^(2^n), never (2²)ⁿ
    expect(typeset("user_id and max_len")).toBe("user_id and max_len");
  });

  it("leaves the notation a learner is asked to type", () => {
    expect(typeset("Write it as a power of two, such as 2^-10.")).toBe("Write it as a power of two, such as 2^-10.");
  });

  it("leaves programs alone, in code marks or not", () => {
    for (const code of ["a[i] ^= b;", "x_i = data['x']", "cudaError_t", "self.a_b", "int d_x;"]) expect(typesetCode(code)).toBe(code);
    expect(typesetCode("O(n^2)")).toBe("O(n²)");
    expect(typeset("int* p = get(e); if (p != 0) use(p);")).toBe("int* p = get(e); if (p != 0) use(p);");
    expect(typeset("def f(n): if n <= 0: return g(n)")).toBe("def f(n): if n <= 0: return g(n)");
  });
});

describe("formulas in Markdown", () => {
  it("reads both ways of writing them, inline and on their own", () => {
    expect(plainText(parseInline("so $x^2$ and \\(a_1\\)"))).toBe("so x² and a₁");
    expect(parseBlocks("By\n$$\n\\frac{a}{b}\n$$\nthen\n\\[ x \\]").map((b) => b.kind)).toEqual(["paragraph", "math", "paragraph", "math"]);
  });

  it("reads prices and shell names as what they are", () => {
    for (const text of ["from $5 to $10", "$HOME and $PATH", "costs $3"]) expect(parseInline(text).every((n) => n.kind === "text")).toBe(true);
  });

  it("joins the lines of a book and keeps those of a chat; anchors come apart from titles", () => {
    expect(plainText((parseBlocks("a\nb", { wrapped: true })[0] as { content: [] }).content)).toBe("a b");
    expect(parseBlocks('## <a id="3.6"></a>3.6 Title')[0]).toMatchObject({ anchor: "3.6", content: [{ kind: "text", text: "3.6 Title" }] });
  });
});

/* The cases of a review of how formulas are drawn, against a learner's screenshots of another app
 * that writes clean Unicode on a line (`d = √810 ≈ 28.46 m`, `(x − ½)²`, `π rad = 180°`). Each
 * input is a text of the courses or what a tutor writes; each expected value is what is shown. */

describe("a word is never raised letter by letter (it read e⁻ˡᵃᵐᵇᵈᵃ)", () => {
  it.each([
    ["P(X = k) = e^(-lambda) lambda^k / k! = e^(-3) x 9 / 2", "P(X = k) = e^(-λ) λᵏ / k! = e⁻³ × 9 / 2"],
    ["e^(-lambda) lambda^0 / 0!", "e^(-λ) λ⁰ / 0!"],
    ["S(t) = e^(-lambda t)", "S(t) = e^(-λ t)"], // the space was dropped too: one word
    ["1 / (1 + e^(-eta))", "1 / (1 + e^(-η))"],
    ["e^(sin x) and 3^(lg n)", "e^(sin x) and 3^(lg n)"], // a function's name is a word too
    ["e^(x ln 3)", "e^(x ln 3)"],
  ])("%s", (source, shown) => expect(typeset(source)).toBe(shown));

  it.each([
    ["the integral of e^(kx) is e^(kx)/k", "the integral of eᵏˣ is eᵏˣ/k"], // was e^(kx): two letters are a product
    ["(m^e)^d = m^(ed)", "(mᵉ)ᵈ = mᵉᵈ"],
    ["f(x, y) = e^(xy)", "f(x, y) = eˣʸ"],
  ])("raises two letters that are a product: %s", (source, shown) => expect(typeset(source)).toBe(shown));

  it("still raises a letter, a number and a sum of them (control)", () => {
    expect(typeset("e^(-x) and x^(n+1) and 2^(2n)")).toBe("e⁻ˣ and xⁿ⁺¹ and 2²ⁿ");
  });
});

describe("every power of a token is raised, not only the first; a tower is not", () => {
  it.each([
    ["x^5/e^x", "x⁵/eˣ"],
    ["e^x/x^100", "eˣ/x¹⁰⁰"],
    ["(n/2^j)^2 = n^2/4^j", "(n/2ʲ)² = n²/4ʲ"],
    ["||x||^2 = ||x_r||^2", "‖x‖² = ‖xᵣ‖²"],
    ["(m^e)^d", "(mᵉ)ᵈ"],
    ["sigmoid(x) = 1 / (1 + e^-x)", "sigmoid(x) = 1 / (1 + e⁻ˣ)"],
    ["A^+ = (A^T A)^-1 A^T", "A⁺ = (Aᵀ A)⁻¹ Aᵀ"],
    ["n^1.5 lg^3 n", "n^1.5 lg³ n"], // no raised point in Unicode: left as written
    ["x^(1/3)", "x^(1/3)"],
    ["2^2^n", "2^2^n"],
  ])("%s", (source, shown) => expect(typeset(source)).toBe(shown));

  it("draws 2^|A| and A^+ raised in two dimensions too", () => {
    expect(plain("|P(A)| = 2^|A|")).toBe("|P(A)| = 2^|A|");
    expect(parsePlain("2^|A|")).toMatchObject({ kind: "script", sup: { kind: "text", text: "|A|" } });
    expect(plain("A^+ = (A^T A)^-1 A^T")).toBe("A⁺ = (Aᵀ A)⁻¹ Aᵀ");
  });
});

describe("TeX as a tutor writes it", () => {
  it.each([
    ["\\left(x-\\tfrac12\\right)^2 - 8 > x^2 + x + \\tfrac14", "(x−½)² − 8 > x² + x + ¼"], // was (x − 12/())²
    ["\\frac{a}{2}", "a/2"],
    ["\\frac32", "3/2"],
    ["x^{10} + x^23", "x¹⁰ + x²3"], // as TeX prints it
    ["4x - 10^\\circ = 3x + 10^{\\circ} \\Rightarrow x = 20^\\circ", "4x − 10° = 3x + 10° ⇒ x = 20°"],
    ["\\pi\\,\\text{rad} = 180^\\circ", "π rad = 180°"],
    ["\\triangle ABC", "△ABC"],
    ["\\Diamond", "◇"],
    ["a \\equiv b \\pmod{n}", "a ≡ b (mod n)"],
    ["a \\bmod b", "a mod b"],
    ["e^{i\\pi}", "e^(iπ)"],
    ["\\text{sen}\\,x\\cos x", "sen x cos x"],
    ["2\\sin x\\cos x", "2 sin x cos x"],
    ["\\sin\\theta", "sin θ"],
    ["\\sin^2\\theta + \\cos^2\\theta = 1", "sin² θ + cos² θ = 1"],
    ["\\cos(x)", "cos(x)"], // control: a bracket needs no space
  ])("%s", (source, shown) => expect(tex(source)).toBe(shown));

  it("keeps a half's value in two dimensions: 1 over 2, never 12 over nothing", () => {
    expect(parseTex("\\tfrac12")).toEqual({ kind: "fraction", over: { kind: "text", text: "1" }, under: { kind: "text", text: "2" } });
  });

  it("reads degrees in a sentence of a chat", () => {
    expect(plainText(parseInline("so $x = 20^\\circ$"))).toBe("so x = 20°");
  });
});

describe("Greek names are letters where a formula is around them, and names elsewhere", () => {
  it.each([
    ["Poisson with lambda = 6", "Poisson with λ = 6"],
    ["1 - alpha, the confidence level", "1 - α, the confidence level"],
    ["Let sigma(x) = 1/(1 + e^(-x))", "Let σ(x) = 1/(1 + e⁻ˣ)"],
    ["u . v = ||u|| ||v|| cos(theta), so theta = 90 degrees", "u · v = ‖u‖ ‖v‖ cos(θ), so θ = 90 degrees"],
    ["learning rate alpha = 0.25", "learning rate α = 0.25"],
    ["(lambda / 2) ||w||^2", "(λ / 2) ‖w‖²"],
    ["eta = eta0 * gamma^floor(epoch / step_size)", "η = η0 · γ^floor(epoch / step_size)"],
    ["about 68% within 1 sigma, 95% within 2 sigma", "about 68% within 1 σ, 95% within 2 σ"],
  ])("%s", (source, shown) => expect(typeset(source)).toBe(shown));

  it.each([
    "machine epsilon",
    "the alpha channel (alpha channel) and the alphabet",
    "a beta version of the app",
    "with learning rate eta",
    "Beta(a, b) is a distribution",
    // Labels of versions, and a word before the bracket: names, not letters.
    'beta.2 < beta.11 because 2 < 11 numerically; any beta < rc.1 because "beta" < "rc" alphabetically',
    "un valor por defecto (evaluado al crear la lambda), functools.partial",
    "a closure (for example a zero-argument lambda), and a small loop",
    "the chi-square test, la prueba chi-cuadrado",
  ])("leaves the name in: %s", (words) => expect(typeset(words)).toBe(words));

  it.each([
    ["tau_next = 0.5 * t_last + 0.5 * tau_previous", "τ_next = 0.5 × t_last + 0.5 × τ_previous"], // was tau_next beside τ_previous
    ["X ~ Normal(mu, sigma)", "X ~ Normal(μ, σ)"], // was Normal(mu, σ)
    ["find d with 7d ≡ 1 (mod phi)", "find d with 7d ≡ 1 (mod φ)"],
    ["two categorical variables in one table -> chi-square independence", "two categorical variables in one table → chi-square independence"], // was χ-square
  ])("writes every name of one formula alike: %s", (source, shown) => expect(typeset(source)).toBe(shown));
});

describe("structure lines that are formulas are drawn as formulas", () => {
  it.each([
    ["z = (x - mu) / sigma", "z = (x − μ)/σ"],
    ["precision = TP / (TP + FP)", "precision = TP / (TP + FP)"],
    ["accuracy = (TP + TN) / (TP + TN + FP + FN)", "accuracy = (TP + TN)/(TP + TN + FP + FN)"],
    ["z = (x - mean) / sd", "z = (x − mean) / sd"],
    ["P(n, k) = n! / (n - k)!", "P(n, k) = n! / (n − k)!"],
    ["P(A | B) = P(B | A) P(A) / P(B)", "P(A | B) = P(B | A) P(A) / P(B)"],
    ["w <- w - alpha * dL/dw", "w ← w − α · dL/dw"],
    ["w <- w - eta grad L(w)", "w ← w − η ∇ L(w)"],
    ["v <- beta v + grad L(w); w <- w - eta v", "v ← β v + ∇ L(w); w ← w − η v"],
    ["u . v = ||u|| ||v|| cos(theta)", "u · v = ‖u‖ ‖v‖ cos(θ)"],
    ["||dx|| / ||x|| <= kappa(A) ||db|| / ||b||", "‖dx‖ / ‖x‖ ≤ κ(A) ‖db‖ / ‖b‖"],
    ["dy/dx = dy/du * du/dx", "dy/dx = dy/du · du/dx"],
    ["estimate +- z* x SE", "estimate ± z* × SE"],
    ["b1 +- t* x SE(b1)", "b1 ± t* × SE(b1)"],
  ])("%s", (line, shown) => {
    expect(isFormula(line)).toBe(true);
    expect(plain(line)).toBe(shown);
  });

  it.each([
    "be going to = plan/intention",
    "by + day/time (= no later than)",
    "rows per page = floor(page size / row size); pages = ceil(rows / rows per page)",
    "`LOCK=NONE` / `SHARED` / `EXCLUSIVE` asserts how much concurrency is allowed",
    "for (; i <= n; i += i & -i) t[i] += d;",
  ])("and words or a program are not: %s", (line) => expect(isFormula(line)).toBe(false));

  it("draws the dimensions of a matrix with a times sign, and a variable x as a letter", () => {
    expect(plain("(m x n) times (n x p)")).toBe("(m × n) times (n × p)");
    expect(plain("a x + b")).toBe("a x + b");
  });
});

describe("limits and integrals written in words", () => {
  it.each([
    ["What does lim_(x->a) f(x) = L say?", "What does lim_(x→a) f(x) = L say?"],
    ["lim_(x->1+) f(x)", "lim_(x→1+) f(x)"],
    ["Compute lim_(x->inf) (6x^3 - x)/(2x^3 + 5x^2)", "Compute lim_(x→∞) (6x³ - x)/(2x³ + 5x²)"],
    ["as x -> inf", "as x → ∞"],
    ["integral of x^n dx = x^(n+1)/(n+1) + C", "∫ xⁿ dx = xⁿ⁺¹/(n+1) + C"],
    ["the integral from 0 to inf of e^(-x) dx", "the ∫₀^∞ e⁻ˣ dx"],
    ["the integral of a constant is a line", "the integral of a constant is a line"], // no dx: words
  ])("%s", (source, shown) => expect(typeset(source)).toBe(shown));

  it("draws ∫ with its bounds in two dimensions", () => {
    expect(plain("integral from a to b of f(x) dx = F(b) - F(a)")).toBe("∫ₐᵇ f(x) dx = F(b) − F(a)");
    expect(plain("integral of x^n dx = x^(n+1)/(n+1) + C")).toBe("∫ xⁿ dx = xⁿ⁺¹/(n+1) + C");
    expect(plain("E[g(X, Y)] = double integral of g(x, y) p(x, y) dA")).toBe("E[g(X, Y)] = ∬ g(x, y) p(x, y) dA"); // was "double ∫"
  });

  it("keeps two formulas on one line apart, as a book's fence prints them", () => {
    // Closed up, `+ b G` and `C(n, n − k) C(n, 0)` read as products.
    expect(plain("Y = X W^T + b       G = dL/dY")).toBe("Y = X Wᵀ + b\u2003\u2003G = dL/dY");
    expect(plain("C(n, k) = C(n, n - k)      C(n, 0) = 1")).toBe("C(n, k) = C(n, n − k)\u2003\u2003C(n, 0) = 1");
    expect(plain("   + alpha * ||w||_1")).toBe(" + α · ‖w‖₁"); // an indent is not a gap
  });

  it("raises a call whole and reads a Greek name with its prime", () => {
    expect(plain("y = f(x)^g(x): ln(y) = g ln(f)")).toBe("y = f(x)ᵍ⁽ˣ⁾: ln(y) = g ln(f)"); // was f(x)ᵍ(x)
    expect(plain("da/dz = diag(phi'(z_1), phi'(z_m))")).toBe("da/dz = diag(φ′(z₁), φ′(zₘ))"); // was phi′
    expect(plain("e^x(1 + x)")).toBe("eˣ(1 + x)"); // control: a bracket of more is a factor
  });
});

describe("a sentence is typeset unless that very span is to be typed or is a program", () => {
  it.each([
    ["A training loss L(t) flattens out, like e^(-t).", "A training loss L(t) flattens out, like e⁻ᵗ."],
    ["behaves like x^2/x^3 = 1/x", "behaves like x²/x³ = 1/x"],
    ["grows like 1.2^k", "grows like 1.2ᵏ"],
    ["the error scales like x^2", "the error scales like x²"],
    ["needs X^T X (p x p) and a solve that grows roughly like p^3", "needs Xᵀ X (p × p) and a solve that grows roughly like p³"],
    ["(for (x - 1)^2, x_(n+1) - 1 = (x_n - 1)/2)", "(for (x - 1)², xₙ₊₁ - 1 = (xₙ - 1)/2)"],
    ["both give 0 for (x - m)^3", "both give 0 for (x - m)³"],
    ["span R^3; Q^T Q = I, which for (1, 1, 1) gives", "span R³; Qᵀ Q = I, which for (1, 1, 1) gives"],
    // The guard's purpose: the notation to type stays, and only it.
    ["A number written like 2^-10 is small, and x^2 is not", "A number written like 2^-10 is small, and x² is not"],
    ["Write it as a power of two, such as 2^-10.", "Write it as a power of two, such as 2^-10."],
    // Showing a formula is not asking for it: these were left half raised.
    ["use a large prime such as 2^61 - 1 and a random base", "use a large prime such as 2⁶¹ - 1 and a random base"],
    ["languages such as {a^i b^j c^k : i = j or j = k}", "languages such as {aⁱ bʲ cᵏ : i = j or j = k}"],
    ["Write ||x||^2 = x^T I x and use grad(x^T A x)", "Write ‖x‖² = xᵀ I x and use grad(xᵀ A x)"],
    ["cualquier producto de la forma M^T M", "cualquier producto de la forma Mᵀ M"],
    ["Como e^y > 0 para todo y, ln responde a", "Como eʸ > 0 para todo y, ln responde a"],
  ])("%s", (source, shown) => expect(typeset(source)).toBe(shown));

  it("still leaves a written-out program whole (control)", () => {
    for (const code of ["for (int i = 0; i < n; i++) s += a[i]^2;", "while (lo < hi) mid = x^2;", "if (p != 0) use(p^2);"]) expect(typeset(code)).toBe(code);
  });
});

describe("subscripts with a mark and a number", () => {
  it.each([
    ["p_hat1 = 0.5 and p_hat2 = 0.4, so p_hat1 - p_hat2", "p̂₁ = 0.5 and p̂₂ = 0.4, so p̂₁ - p̂₂"],
    ["standard error of x_bar1 - x_bar2", "standard error of x̄₁ - x̄₂"],
    ["t = d_bar / (s_d / sqrt(n))", "t = d̄ / (s_d / √(n))"], // d has no small letter: left
    ["the mixed partials f_xy and f_yx", "the mixed partials f_xy and f_yx"],
  ])("%s", (source, shown) => expect(typeset(source)).toBe(shown));
});

describe("ASCII signs, as the screenshots write them", () => {
  it.each([
    ["f(x) * g(x)", "f(x) · g(x)"],
    ["9 - 3 * 4 = -3", "9 - 3 × 4 = -3"],
    ["b1 = r * sy / sx, then b0 = ȳ - b1 * x̄", "b1 = r · sy / sx, then b0 = ȳ - b1 · x̄"],
    ["a 5 x 5 matrix", "a 5 × 5 matrix"],
    ["In the update w <- w - alpha * dL/dw", "In the update w ← w - α · dL/dw"],
    ["w <- w - eta g", "w ← w - η g"],
    ["edges a->b, b->c, c->a", "edges a→b, b→c, c→a"],
    ["1->2, 2->3", "1→2, 2→3"],
    ["f(x) = ||Ax - b||^2", "f(x) = ‖Ax - b‖²"],
    ["(1 / (2n)) * ||y - Xw||^2 + alpha * |w|", "(1 / (2n)) · ‖y - Xw‖² + α · |w|"],
  ])("%s", (source, shown) => expect(typeset(source)).toBe(shown));

  it.each(["call p->next and node->next", "a || b || c is true", "x is a variable", "z* is the critical value", "parsers evaluate * first", "SELECT * FROM t WHERE a = 2", "model = Ridge(alpha=0.1)", "done = [0.0] * len(stages)"])("leaves what is not a formula: %s", (words) =>
    expect(typeset(words)).toBe(words),
  );

  it.each([
    // A grammar's token, three-address code and an operator alone (compilers).
    "E => T => T * F => F * F => id * F => id * id: five steps.",
    "id + (id * id)",
    "t1 = a * b, t2 = c * d, t3 = t1 + t2",
    "Left: q = 5 * r; w = q - q; print w, three instructions.",
    "x = 4 * ;",
    // The sign spoken of, and Python's operators.
    "The * sits lower, inside the left subtree, which is why it binds tighter.",
    "// has the precedence of * and /, higher than +",
    "input() returns a str, and str * int repeats the string",
    "a - (a // b) * b, so the remainder",
  ])("keeps a program's star: %s", (words) => expect(typeset(words).replace(/⇒/g, "=>")).toBe(words));

  it("keeps a spaced star out of emphasis, so that it can be a times sign", () => {
    const text = (nodes: Inline[]) => nodes.every((n) => n.kind === "text");
    expect(text(parseInline("b1 = r * sy / sx, then b0 = y - b1 * x"))).toBe(true);
  });
});

describe("edge cases of a second review", () => {
  it.each(["Then * to select", "Press * or # to go back", "Is * it the key?", "use * as a wildcard"])("keeps a star between words of prose: %s", (words) =>
    expect(typeset(words)).toBe(words),
  );

  it.each([
    ["r * sy and mean * sd", "r · sy and mean · sd"], // a variable's name has no vowel
    ["f(x) * g(x)", "f(x) · g(x)"],
    ["3 * 4", "3 × 4"],
  ])("still writes times between variables (control): %s", (source, shown) => expect(typeset(source)).toBe(shown));

  it.each([
    ["Type it like 2^-10", "Type it like 2^-10"],
    ["Enter the result as 2^-10, not 0.001", "Enter the result as 2^-10, not 0.001"],
    ["Write your answer as 2^-10 and x^2 stays raised", "Write your answer as 2^-10 and x² stays raised"],
  ])("leaves the span to type when words come between: %s", (source, shown) => expect(typeset(source)).toBe(shown));

  it.each([
    ["Type it. Then x^2 grows like 2^-10", "Type it. Then x² grows like 2⁻¹⁰"], // another clause
    ["write A^k x0 term by term", "write Aᵏ x0 term by term"],
  ])("raises what is shown, not asked for (control): %s", (source, shown) => expect(typeset(source)).toBe(shown));

  it.each(["If n >= 2 then stop.", "Is A <= B always?", "Go back <- to the menu", "If x >= 0 the root is real"])("a sentence with a comparison is not a formula line: %s", (line) =>
    expect(isFormula(line)).toBe(false),
  );

  it.each(["x >= 0", "w <- w - alpha * dL/dw", "a <= b", "0 <= p <= 1", "x_n >= x_(n+1)"])("a comparison is still one (control): %s", (line) => expect(isFormula(line)).toBe(true));

  it.each([
    ["\\frac34 + \\frac58", "3/4 + 5/8"],
    ["\\frac12 x + \\frac{7}{9}", "1/2 x + 7/9"],
    ["\\frac12 + \\frac34", "½ + ¾"], // every one has a glyph
    ["\\frac{a}{b} + \\frac12", "a/b + ½"], // a fraction of letters has none to have
  ])("writes the fractions of one formula alike: %s", (source, shown) => expect(tex(source)).toBe(shown));
});

/* A UX review on the emulator (screens of the Calculus course): formulas left as raw text, and
 * words drawn as a formula. Each input is a line of the course as it is written. */

const shown = (parts: (string | MathNode)[]) => parts.map((part) => (typeof part === "string" ? part : `[${toText(part)}]`)).join("");

describe("what Unicode cannot write on a line is drawn, never left as ^ or _", () => {
  it.each([
    ["partial sums S_N = a_1 + ... + a_N approach", "partial sums [S_N] = a₁ + ... + [a_N] approach"],
    ["sum_(n=0)^inf 5 (0.2)^n = 5 / 0.8 = 6.25", "[∑ₙ₌₀^∞] 5 (0.2)ⁿ = 5 / 0.8 = 6.25"],
    ["sum_(n=1)^inf (-1)^(n+1)/n = 1 - 1/2", "[∑ₙ₌₁^∞] (-1)ⁿ⁺¹/n = 1 - 1/2"],
    ["the series and integral from 1 to inf of f(x) dx converge", "the series and [∫₁^∞] f(x) dx converge"],
    ["e^(-x^2) = 1 - x^2 + x^4/2 - ...", "[e^(−x²)] = 1 - x² + x⁴/2 - ..."],
  ])("%s", (source, parts) => expect(shown(typesetParts(source))).toBe(parts));

  it("reads a sum's limits as a sum's, in two dimensions", () => {
    const [sum] = typesetParts("sum_(n=0)^inf a r^n");
    expect(sum).toMatchObject({ kind: "script", base: { text: "∑" }, sup: { text: "∞" } });
    expect(toText((sum as Extract<MathNode, { kind: "script" }>).sub!)).toBe("n=0");
  });

  it.each(["user_id and max_len, t_last", "2^2^n", "Write it as a power of two, such as 2^-10.", "int* p = get(e); if (p != 0) use(p^2);"])("leaves names, a tower, what is to be typed and a program (control): %s", (source) =>
    expect(typesetParts(source)).toEqual([typeset(source)]),
  );
});

describe("the word sum before a term is the sign", () => {
  it.each([
    ["A series sum a_n converges", "A series ∑ aₙ converges"],
    ["the harmonic series sum 1/n diverges", "the harmonic series ∑ 1/n diverges"],
    ["sum n/(n + 1) diverges (terms -> 1); sum 1/(n^2 + 3) converges", "∑ n/(n + 1) diverges (terms → 1); ∑ 1/(n² + 3) converges"],
    ["sum x^n / 3^n: R = 3", "∑ xⁿ / 3ⁿ: R = 3"],
    ["sum n/2^n: ratio -> 1/2, converges", "∑ n/2ⁿ: ratio → 1/2, converges"],
    ["exactly when abs(r) < 1", "exactly when |r| < 1"],
  ])("%s", (source, written) => expect(typeset(source)).toBe(written));

  it.each(["the sum of the terms", "normalised to sum 1", "a sum to remember"])("and a word elsewhere (control): %s", (words) => expect(typeset(words)).toBe(words));

  it.each([
    ["The partial sum S_N tends to S.", "The partial sum S_N tends to S."],
    ["The sum S_N is finite", "The sum S_N is finite"],
    ["and its sum S_n grows", "and its sum Sₙ grows"],
    ["the partial sum s_n settles", "the partial sum sₙ settles"],
  ])("and a sum that is named, a noun: %s", (source, written) => {
    expect(typeset(source)).toBe(written);
    expect(typesetParts(source).filter((part) => typeof part === "string").join("")).not.toContain("∑");
  });

  it("still the sign before a term (control)", () => {
    expect(typeset("sum a_n converges")).toBe("∑ aₙ converges");
    expect(shown(typesetParts("sum a_n converges"))).toBe("∑ aₙ converges");
  });

  it("writes abs(x) as |x| in a formula, and leaves it in words about a program", () => {
    expect(typeset("Call abs(x) in Python.")).toBe("Call abs(x) in Python.");
    expect(typeset("exactly when abs(r) < 1")).toBe("exactly when |r| < 1");
    expect(typeset("d = abs(a - b)")).toBe("d = |a - b|");
  });

  it("leaves a script on a section's number", () => {
    expect(typesetParts("See Section 2_1 and § 3_2.")).toEqual(["See Section 2_1 and § 3_2."]);
  });

  it("in a structure line too", () => {
    expect(plain("a_n not -> 0: diverges; sum 1/n^p converges iff p > 1")).toBe("aₙ not → 0: diverges; ∑ 1/nᵖ converges iff p > 1");
  });
});

describe("a formula written as code is drawn as a formula; a program stays code", () => {
  it.each([
    ["a_n = (2n + 1) / (n + 3) -> 2", "aₙ = (2n + 1) / (n + 3) → 2"],
    ["abs(r) < 1", "|r| < 1"],
    ["r^n -> 0", "rⁿ → 0"],
    ["x_{n+1} = g(x_n)", "xₙ₊₁ = g(xₙ)"],
  ])("%s", (span, written) => {
    expect(isFormulaCode(span)).toBe(true);
    expect(typesetCode(span)).toBe(written);
  });

  it("draws what has no letters in two dimensions", () => {
    expect(shown(typesetParts("integral_1^inf e^(-x^2) dx"))).toBe("[∫₁^∞] [e^(−x²)] dx");
  });

  it.each(["lo = mid + 1", "1 ^ 4 ^ 5 = 0", "compute_86", "O_NONBLOCK", "s >= lastEnd", "x >= a AND x <= b", "--prec-sqrt", ">=1.4.2, <1.5.0", "Conv2d(c_in, c_out, k)", "P -> F ^ P", "s = (s - 1) & m", "x_i = data['x']", "i <= n", "lo <= hi", "n >= 0", "0 <= x <= 15", "t1 = t1 -> t2", "a_b", "x_i"])(
    "and code is not: %s",
    (span) => expect(isFormulaCode(span)).toBe(false),
  );
});

describe("a screen reader hears a sentence whole, with its drawn formulas in their place", () => {
  it("says the formula drawn inside the sentence, in order", () => {
    const content = parseInline("Its partial sums S_N = a_1 + ... + a_N approach a **limit**.");
    expect(spokenText(content)).toBe("Its partial sums S_N = a₁ + ... + a_N approach a limit.");
    expect(spokenTypeset("e^(-x^2) = 1 - x^2")).toBe("e^(−x²) = 1 - x²");
  });

  it("leaves a sentence with nothing drawn to its own text (control)", () => {
    expect(spokenText(parseInline("x^2 grows"))).toBeNull();
  });
});

describe("inside a formula, words are words and a number one number", () => {
  const texts = (node: MathNode): string[] =>
    node.kind === "text" ? [node.text]
    : node.kind === "row" ? node.items.flatMap(texts)
    : node.kind === "group" || node.kind === "root" ? texts(node.of)
    : node.kind === "script" ? [node.base, node.sub, node.sup].flatMap((part) => (part ? texts(part) : []))
    : [];

  it("keeps a name with a number in it whole, and a number in e-notation", () => {
    const step = texts(parsePlain("error ≈ C1 h^p + C2 eps/h: in float64 the best h is about 1e-8 (forward), 1.7e-7"));
    expect(step).toEqual(expect.arrayContaining(["float64", "1e−8", "1.7e−7"]));
    expect(step).not.toContain("e");
    expect(texts(parsePlain("log1p(x) = ln(1 + x)"))).toContain("log1p");
    expect(plain("eta = eta0 + x2")).toBe("η = η0 + x2"); // a Greek name and its number are a letter and a number
  });

  it.each([
    ["the", true], ["ratio", true], ["converges", true], ["verdict", true], ["float64", true], ["log1p", true],
    ["lim", false], ["sin", false], ["dx", false], ["TP", false], ["x", false], ["ε", false], ["1e−8", false],
  ])("a word of the sentence, upright in its letters: %s", (word, prose) => expect(isProseWord(word)).toBe(prose));

  it("reads abs(x) as |x| and the words around it as words", () => {
    expect(plain("lim_{n->inf} a_n = L:  for every epsilon > 0, abs(a_n - L) < epsilon for all large n")).toBe("lim_(n→∞) aₙ = L: for every ε > 0, |aₙ − L| < ε for all large n");
  });
});

describe("a long formula breaks after a space, never after a sign", () => {
  const lines = (source: string) => formulaChunks(parsePlain(source)).map((chunk) => chunk.map(toText).join(""));

  it.each([
    "e^x = sum x^n/(n!), sin x = sum (-1)^n x^(2n+1)/(2n+1)!, cos x = sum (-1)^n x^(2n)/(2n)!",
    "L = lim |a_(n+1) / a_n|: L < 1 converges, L > 1 diverges, L = 1 no verdict",
    "lim_{n->inf} a_n = L:  for every epsilon > 0, abs(a_n - L) < epsilon for all large n",
    "R = lim |c_n / c_(n+1)| (the ratio test on the terms)",
    "error ≈ C1 h^p + C2 eps/h: forward p = 1, central p = 2; in float64 the best h is about 1e-8 (forward), 1e-5 (central)",
    "log1p(x) = ln(1 + x)",
  ])("%s", (source) => {
    const chunks = lines(source);
    for (const chunk of chunks) {
      expect(chunk).not.toMatch(/^\s/); // no line begins with a space
      expect(chunk.trimEnd()).not.toMatch(/[-−+=<>≤≥≈/·×→∑]$|(?:^|\s)(?:lim|sin|cos)$/); // nor ends on a sign
    }
    expect(chunks.join("")).toBe(plain(source).replace(/\u2003/g, " "));
  });

  it("keeps a call whole, and lets a bracket of words wrap", () => {
    expect(lines("log1p(x) = ln(1 + x)")[0]).toBe("log1p(x) ");
    expect(lines("x^(2n+1)/(2n+1)! + 1")[0]).toBe("x²ⁿ⁺¹/(2n+1)! ");
    expect(lines("R = lim |c_n / c_(n+1)| (the ratio test on the terms)")).toEqual(["R ", "= lim |cₙ/cₙ₊₁| ", "(the ", "ratio ", "test ", "on ", "the ", "terms)"]);
  });
});
