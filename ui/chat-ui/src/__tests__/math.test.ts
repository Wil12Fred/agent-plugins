import { isFormula, parsePlain, parseTex, toText, typeset, typesetCode, type MathNode } from "../math";
import { parseBlocks, parseInline, plainText } from "../markdown";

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
