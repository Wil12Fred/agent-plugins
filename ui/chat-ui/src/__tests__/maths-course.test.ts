/* A maths course's code and code blocks, typeset (the UX review of the Calculus book, chapter 12),
 * and the prose fixes that came with it: `E[X]` is a formula's, `d/dmu` a derivative's. */

import { isMathsCode, mathsSource, spokenTypeset, typeset } from "../math";
import { mathsBlock, spokenBlock } from "../maths-block";
import { codeFormula, parseInline, spokenText } from "../markdown";

const shown = (span: string) => spokenTypeset(mathsSource(span));

describe("a maths course's code spans", () => {
  it.each([
    ["a_n -> 0", "aₙ → 0"],
    ["p <= 1", "p ≤ 1"],
    ["R = inf", "R = ∞"],
    ["sum n x^(n - 1)", "∑ n xⁿ⁻¹"],
    ["sum 1/n^p", "∑ 1/nᵖ"],
    ["integral 1/x^p", "∫ 1/xᵖ"],
    ["x != 5", "x ≠ 5"],
    ["f: Z -> Z", "f: Z → Z"],
    ["abs(x) < 1", "|x| < 1"],
    ["e_{n+1} ~ r e_n", "eₙ₊₁ ≈ r eₙ"],
    ["rho = lim abs(a_{n+1} / a_n)", "ρ = lim |aₙ₊₁ / aₙ|"],
    ["eta", "η"],
    ["(-inf, 0]", "(-∞, 0]"],
    ["f + lambda g", "f + λ g"],
    ["T_3(x) = 1 + x + x^2/2 + x^3/6", "T₃(x) = 1 + x + x²/2 + x³/6"],
    ["4x_1 + x_2 = 5", "4x₁ + x₂ = 5"],
    ["(-1)^(i+j) a_ij det(M_ij)", "(-1)ⁱ⁺ʲ aᵢⱼ det(Mᵢⱼ)"],
    ["C e_n^2", "C eₙ²"],
  ])("%s is %s", (span, printed) => {
    expect(isMathsCode(span)).toBe(true);
    expect(shown(span)).toBe(printed);
  });

  it.each(["np.linalg.solve(A, b)", "x += 1", "-7 % 2 = 1", "all([])", "concept-map.json", "tests_pass and reviewed", "arcsin", "UNION", "[[1, 2], [2, 1]]", "print(x)", "git commit", "cd /tmp", "list.append", "sorted(xs)", "float('inf')"])(
    "%s stays code",
    (span) => expect(isMathsCode(span)).toBe(false),
  );

  it("writes inf as ∞ beside any sign, and alone", () => {
    expect(shown("inf / inf")).toBe("∞ / ∞");
    expect(shown("+inf")).toBe("+∞");
    expect(shown("inf")).toBe("∞");
  });

  it("is drawn as maths only in a maths course; elsewhere only a plain formula is", () => {
    expect(codeFormula("p <= 1", true)).toBe("p ≤ 1");
    expect(codeFormula("p <= 1", false)).toBeNull();
    expect(codeFormula("a_n = (2n + 1) / (n + 3) -> 2", false)).toBe("a_n = (2n + 1) / (n + 3) -> 2");
    expect(spokenText(parseInline("Concluding convergence from `a_n -> 0` and `R = inf`, then `sum_{n=0}^inf x^n`."), true)).toContain("aₙ → 0");
  });
});

describe("a maths course's code blocks", () => {
  it("lines stay lines, as they are read", () => {
    const block = mathsBlock("sum 1/n^p:  converges iff p > 1\n0 <= a_n <= b_n:  sum b_n converges  =>  sum a_n converges\nratio test:  rho = lim abs(a_{n+1} / a_n);  rho < 1 converges", true);
    expect(block?.kind).toBe("lines");
    expect(spokenBlock(block!)).toBe("∑ 1/nᵖ:\u2003converges iff p > 1. 0 ≤ aₙ ≤ bₙ:\u2003∑ bₙ converges\u2003⇒\u2003∑ aₙ converges. ratio test:\u2003ρ = lim |aₙ₊₁ / aₙ|;\u2003ρ < 1 converges");
  });

  it("columns lined up stay a table: every column, the widest one to wrap", () => {
    const block = mathsBlock(
      [
        "e^x        = 1 + x + x^2/2! + x^3/3! + ...                   all x",
        "1/(1 - x)  = 1 + x + x^2 + x^3 + ...                         abs(x) < 1",
        "ln(1 + x)  = x - x^2/2 + x^3/3 - x^4/4 + ...                 -1 < x <= 1",
      ].join("\n"),
      true,
    );
    expect(block).toMatchObject({ kind: "table", columns: 3, flexible: 1 });
    if (block?.kind !== "table") throw new Error("a table");
    expect(block.rows.map((row) => row.map((cell) => spokenTypeset(cell.text)))).toEqual([
      ["eˣ", "= 1 + x + x²/2! + x³/3! + …", "all x"],
      ["1/(1 - x)", "= 1 + x + x² + x³ + …", "|x| < 1"],
      ["ln(1 + x)", "= x - x²/2 + x³/3 - x⁴/4 + …", "-1 < x ≤ 1"],
    ]);
  });

  it("a line that does not follow the columns spans them", () => {
    const block = mathsBlock("increasing and bounded above  =>  converges\nlinear:     e_{n+1} ~ r e_n         (r < 1)\nquadratic:  e_{n+1} ~ C e_n^2", true);
    if (block?.kind !== "table") throw new Error("a table");
    expect(block.rows[0]).toEqual([{ text: "increasing and bounded above\u2003⇒\u2003converges", column: 0, span: 2 }]);
    expect(block.rows[2].map((cell) => spokenTypeset(cell.text))).toEqual(["quadratic:", "eₙ₊₁ ≈ C eₙ²"]);
  });

  it("a matrix keeps its brackets lined up, its formulas typeset", () => {
    const block = mathsBlock("A_1 = sqrt(3) u_1 v_1^T = [ 1    1   ]\n                          [ 0.5  0.5 ]", true);
    expect(block).toEqual({ kind: "aligned", lines: ["A₁ = √(3) u₁ v₁ᵀ =        [ 1    1   ]", "                          [ 0.5  0.5 ]"] });
  });

  it("a program stays code; outside a maths course, only a block of formulas is maths", () => {
    expect(mathsBlock("x = np.linalg.solve(A, b)       good\nx = np.linalg.inv(A) @ b        slower", true)).toBeNull();
    expect(mathsBlock("for i in range(n):\n    total += x[i]", true)).toBeNull();
    expect(mathsBlock("Run the tests  then deploy", false)).toBeNull();
    expect(mathsBlock("x_(n+1) = x_n - f(x_n) / f'(x_n)", false)?.kind).toBe("lines");
  });
});

describe("what stays code (the review of chat-ui/math-3)", () => {
  it.each(["x = 1\ny = 2", "count = 0\ncount = count + 1", "n = 10\nk = n / 2", "0.1 + 0.2 = 0.30000000000000004"])(
    "outside a maths course, an assignment or a sum with no sign of a formula: %j",
    (text) => expect(mathsBlock(text, false)).toBeNull(),
  );

  it.each(["a = 5\nb = a * 2\nprint(b)", "i = 0\nwhile i < n:\n    i = i + 1", "SELECT * FROM t", "$ ls -la\ntotal 8", "x <- c(1, 2, 3)\nmean(x)"])(
    "in a maths course, one line of a program makes the block code: %j",
    (text) => expect(mathsBlock(text, true)).toBeNull(),
  );

  it("a maths line that starts with a function is still maths", () => {
    expect(mathsBlock("sin(x)     = x - x^3/3! + ...       all x\ncos(x)     = 1 - x^2/2! + ...       all x", true)?.kind).toBe("table");
    expect(mathsBlock("det(A)", true)?.kind).toBe("lines");
  });

  it("a prime is a formula's, not a quote", () => {
    expect(isMathsCode("f'(x) = 2x")).toBe(true);
    expect(isMathsCode("sigma(z)")).toBe(true);
  });
});

describe("prose with an expectation in it (the Expectation concept)", () => {
  it.each([
    ["P(a <= X <= b) = integral from a to b of p(x) dx", "P(a ≤ X ≤ b) = ∫ₐᵇ p(x) dx"],
    ["Its expectation is E[X] = integral of x p(x) dx.", "Its expectation is E[X] = ∫ x p(x) dx."],
    ["X ~ N(mu, 1): d/dmu E[X^2] = E[2(mu + ε)] = 2 mu", "X ~ N(μ, 1): d/dμ E[X²] = E[2(μ + ε)] = 2 μ"],
    ["E_X[l(X, theta)] with dL/dtheta", "E_X[l(X, θ)] with dL/dθ"],
  ])("%s", (sentence, printed) => expect(typeset(sentence)).toBe(printed));

  it("an array's index is still a program's", () => {
    expect(typeset("M[i][j] = lambda * x")).toBe("M[i][j] = lambda * x");
  });
});
