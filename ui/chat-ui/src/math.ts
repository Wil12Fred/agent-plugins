/* Formulas: read from TeX (as a model writes them) or from the plain text the courses are
 * written in (`x^2`, `a_(n+1)`, `sqrt(n)`, `[[1, 2], [3, 4]]`), into one small tree that
 * `Formula.tsx` draws and `toText` writes on a line.
 *
 * Two rules hold everywhere. The value never changes: a fraction is stacked only where reading
 * from left to right gives the same one, and an exponent with no raised letters stays `^(...)`.
 * And what is not understood is shown as it was written. Pure functions, no React. */

export type MathNode =
  | { kind: "text"; text: string }
  | { kind: "row"; items: MathNode[] }
  /** `(...)` as it was written: a script or a fraction may drop the brackets. */
  | { kind: "group"; open: string; close: string; of: MathNode }
  | { kind: "script"; base: MathNode; sub?: MathNode; sup?: MathNode }
  | { kind: "fraction"; over: MathNode; under: MathNode }
  | { kind: "root"; of: MathNode }
  | { kind: "matrix"; rows: MathNode[][]; open: string; close: string };

const SUP: Record<string, string> = Object.fromEntries(
  [..."0123456789+-=()abcdefghijklmnoprstuvwxyzABDEGHIJKLMNOPRTUVWβγδθφχ"].map((c, i) => [c, [..."⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂᵝᵞᵟᶿᵠᵡ"][i]]),
);
const SUB: Record<string, string> = Object.fromEntries(
  [..."0123456789+-=()aehijklmnoprstuvxβγρφχ"].map((c, i) => [c, [..."₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓᵦᵧᵨᵩᵪ"][i]]),
);
SUP["−"] = "⁻";
SUB["−"] = "₋";

function mapped(text: string, table: Record<string, string>): string | null {
  let out = "";
  for (const c of text) {
    if (c === " ") continue;
    if (!table[c]) return null;
    out += table[c];
  }
  return out || null;
}

const GREEK: Record<string, string> = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", rho: "ρ", sigma: "σ", tau: "τ", phi: "φ", varphi: "φ", chi: "χ", psi: "ψ", omega: "ω",
  Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Phi: "Φ", Psi: "Ψ", Omega: "Ω",
};

// --- TeX -------------------------------------------------------------------

const TEX: Record<string, string> = {
  ...GREEK,
  sum: "∑", prod: "∏", int: "∫", iint: "∬", oint: "∮", partial: "∂", nabla: "∇", infty: "∞", pm: "±", mp: "∓", times: "×", cdot: "·", div: "÷", ast: "∗", star: "⋆", circ: "∘", bullet: "•",
  le: "≤", leq: "≤", ge: "≥", geq: "≥", ne: "≠", neq: "≠", approx: "≈", equiv: "≡", sim: "∼", simeq: "≃", cong: "≅", propto: "∝", ll: "≪", gg: "≫",
  in: "∈", notin: "∉", ni: "∋", subset: "⊂", subseteq: "⊆", supset: "⊃", supseteq: "⊇", cup: "∪", cap: "∩", setminus: "∖", emptyset: "∅", varnothing: "∅", forall: "∀", exists: "∃", neg: "¬", lnot: "¬", land: "∧", wedge: "∧", lor: "∨", vee: "∨", oplus: "⊕", otimes: "⊗", perp: "⊥", parallel: "∥", mid: "|", angle: "∠",
  to: "→", rightarrow: "→", leftarrow: "←", leftrightarrow: "↔", Rightarrow: "⇒", implies: "⇒", Leftarrow: "⇐", Leftrightarrow: "⇔", iff: "⇔", mapsto: "↦", uparrow: "↑", downarrow: "↓", longrightarrow: "⟶",
  ldots: "…", dots: "…", cdots: "⋯", vdots: "⋮", ddots: "⋱", langle: "⟨", rangle: "⟩", lfloor: "⌊", rfloor: "⌋", lceil: "⌈", rceil: "⌉", lVert: "‖", rVert: "‖", Vert: "‖", lvert: "|", rvert: "|", vert: "|", prime: "′", dagger: "†", top: "⊤", bot: "⊥", hbar: "ℏ", ell: "ℓ", Re: "ℜ", Im: "ℑ", degree: "°", checkmark: "✓", square: "□",
  quad: "  ", qquad: "    ", colon: ":", lbrace: "{", rbrace: "}",
};
const NAMED = new Set(["sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "log", "ln", "lg", "exp", "lim", "max", "min", "sup", "inf", "arg", "argmax", "argmin", "det", "dim", "ker", "gcd", "Pr", "deg", "mod"]);
const DOUBLE: Record<string, string> = { R: "ℝ", N: "ℕ", Z: "ℤ", Q: "ℚ", C: "ℂ", P: "ℙ", E: "𝔼", F: "𝔽", "1": "𝟙" };
const ACCENT: Record<string, string> = { hat: "̂", widehat: "̂", bar: "̄", overline: "̅", tilde: "̃", widetilde: "̃", vec: "⃗", dot: "̇", ddot: "̈" };
const FONT = new Set(["mathbf", "boldsymbol", "bm", "mathrm", "mathcal", "mathsf", "mathtt", "mathit", "mathfrak", "operatorname", "text", "textbf", "textit", "textrm", "texttt", "mbox"]);
const SILENT = new Set(["displaystyle", "textstyle", "limits", "nolimits", "left", "right", "big", "Big", "bigl", "bigr", "Bigl", "Bigr", "bigg", "Bigg", "biggl", "biggr", "middle", "nonumber", "notag"]);
const FENCES: Record<string, [string, string]> = { matrix: ["", ""], pmatrix: ["(", ")"], bmatrix: ["[", "]"], Bmatrix: ["{", "}"], vmatrix: ["|", "|"], Vmatrix: ["‖", "‖"], smallmatrix: ["", ""], array: ["", ""], cases: ["{", ""], aligned: ["", ""], align: ["", ""], "align*": ["", ""], gathered: ["", ""], split: ["", ""], equation: ["", ""], "equation*": ["", ""] };

const text = (value: string): MathNode => ({ kind: "text", text: value });
const row = (items: MathNode[]): MathNode => (items.length === 1 ? items[0] : { kind: "row", items });

/** The formula `source` writes in TeX. Never throws: an unknown command is shown by its name. */
export function parseTex(source: string): MathNode {
  let i = 0;
  const s = source.replace(/(^|[^\\])%.*$/gm, "$1");

  function command(): string {
    // At a backslash: the name, or the one character after it.
    const name = /^[a-zA-Z]+\*?/.exec(s.slice(i + 1));
    const found = name ? name[0] : s[i + 1] ?? "";
    i += 1 + found.length;
    return found;
  }

  /** `{...}` raw, or the next character: what `\text` and `\begin` take. */
  function raw(): string {
    while (s[i] === " ") i += 1;
    if (s[i] !== "{") return s[i++] ?? "";
    let depth = 0;
    const from = i + 1;
    while (i < s.length) {
      if (s[i] === "\\") i += 1;
      else if (s[i] === "{") depth += 1;
      else if (s[i] === "}" && --depth === 0) break;
      i += 1;
    }
    return s.slice(from, i++);
  }

  function argument(): MathNode {
    while (/\s/.test(s[i] ?? "")) i += 1;
    if (s[i] === "{") {
      i += 1;
      const inner = until("}");
      i += 1;
      return inner;
    }
    return atom() ?? text("");
  }

  function environment(): MathNode {
    const name = raw();
    if (name === "array") raw();
    const rows: MathNode[][] = [[]];
    while (i < s.length) {
      rows[rows.length - 1].push(until("&", "\\\\", "\\end"));
      if (s.startsWith("\\end", i)) {
        i += 4;
        raw();
        break;
      }
      if (s[i] === "&") i += 1;
      else if (s.startsWith("\\\\", i)) {
        i += 2;
        rows.push([]);
      } else break;
    }
    const last = rows[rows.length - 1];
    if (rows.length > 1 && last.every((cell) => !toText(cell).trim())) rows.pop();
    const [open, close] = FENCES[name] ?? ["", ""];
    return { kind: "matrix", rows, open, close };
  }

  function atom(): MathNode | null {
    const c = s[i];
    if (c === undefined) return null;
    if (c === "{") {
      i += 1;
      const inner = until("}");
      i += 1;
      return inner;
    }
    if (/\s/.test(c)) {
      while (/\s/.test(s[i] ?? "")) i += 1;
      return text(" ");
    }
    if (c === "~") return (i += 1), text(" ");
    if (c === "&") return (i += 1), text(" ");
    if (c === "-") return (i += 1), text("−");
    if (c === "'") {
      let primes = "";
      while (s[i] === "'") (primes += "′"), (i += 1);
      return text(primes);
    }
    if (/[0-9]/.test(c)) {
      const number = /^\d+(?:[.,]\d+)*/.exec(s.slice(i))![0];
      i += number.length;
      return text(number);
    }
    if (c !== "\\") return (i += 1), text(c);
    if (s.startsWith("\\\\", i)) return (i += 2), text("  ");
    const name = command();
    if (name === "frac" || name === "dfrac" || name === "tfrac" || name === "cfrac") {
      const over = argument();
      return { kind: "fraction", over, under: argument() };
    }
    if (name === "binom") {
      const over = argument();
      return { kind: "matrix", rows: [[over], [argument()]], open: "(", close: ")" };
    }
    if (name === "sqrt") {
      let index = "";
      if (s[i] === "[") {
        const end = s.indexOf("]", i);
        index = end < 0 ? "" : s.slice(i + 1, end);
        if (end >= 0) i = end + 1;
      }
      const root: MathNode = { kind: "root", of: argument() };
      return index ? row([text(mapped(index, SUP) ?? `${index} `), root]) : root;
    }
    if (name === "begin") return environment();
    if (FONT.has(name)) return text(raw().replace(/\\([{}$%&#_ ])/g, "$1").replace(/\\[a-zA-Z]+/g, (m) => TEX[m.slice(1)] ?? ""));
    if (name === "mathbb") {
      const letters = raw();
      return text([...letters].map((l) => DOUBLE[l] ?? l).join(""));
    }
    if (ACCENT[name]) {
      const under = toText(argument());
      return text([...under].map((l) => l + ACCENT[name]).join(""));
    }
    if (name === "not") {
      const next = toText(atom() ?? text(""));
      return text(next === "=" ? "≠" : next === "∈" ? "∉" : `${next}̸`);
    }
    if (name === "underbrace" || name === "overbrace" || name === "underline" || name === "boxed" || name === "phantom") return argument();
    if (name === "tag" || name === "label") return raw(), text("");
    if (SILENT.has(name)) {
      if (s[i] === ".") i += 1; // \left. draws nothing
      return text("");
    }
    if (NAMED.has(name)) return text(name);
    if (name in TEX) return text(TEX[name]);
    if (/^[,;:! ]$/.test(name)) return text(name === "!" ? "" : " ");
    if (name === "|") return text("‖");
    return text(name); // \{ \} \% \_ and whatever this does not know
  }

  function until(...stops: string[]): MathNode {
    const items: MathNode[] = [];
    while (i < s.length && !stops.some((stop) => s.startsWith(stop, i))) {
      if (s[i] === "}") {
        // Closes nothing: shown, never a reason to stop reading.
        items.push(text("}"));
        i += 1;
        continue;
      }
      if (s[i] === "^" || s[i] === "_") {
        const up = s[i] === "^";
        i += 1;
        const script = argument();
        while (items.length && toText(items[items.length - 1]) === "") items.pop();
        const base = items.pop() ?? text("");
        const onto = base.kind === "script" && (up ? !base.sup : !base.sub) ? base : { kind: "script" as const, base };
        items.push(up ? { ...onto, sup: script } : { ...onto, sub: script });
        continue;
      }
      const next = atom();
      if (next) items.push(next);
    }
    return row(items);
  }

  return until();
}

// --- the courses' plain notation -------------------------------------------

const OPERATORS: [string, string][] = [["<=>", "⇔"], ["<->", "↔"], ["...", "…"], ["<=", "≤"], [">=", "≥"], ["!=", "≠"], ["->", "→"], ["=>", "⇒"], ["<-", "←"], ["+-", "±"], ["||", "‖"]];
const PLAIN_WORDS: Record<string, string> = { ...GREEK, inf: "∞", infinity: "∞" };
/** Signs only where something follows to act on: "the sum of", "normalised to sum 1" are words. */
const SIGNS: Record<string, string> = { sum: "∑", prod: "∏", grad: "∇" };
const ACTS = /^(_|\(| \(| [A-Za-zα-ω](?![A-Za-z])(?!\s[a-z]{2}))/;
const PLAIN_ACCENT: Record<string, string> = { bar: ACCENT.bar, hat: ACCENT.hat, tilde: ACCENT.tilde };
const WORD = /^[A-Za-zΑ-Ωα-ωℝℕℤℚℂ]+['′]*/;

/** Whether a line is a formula, and not words that happen to hold a slash ("am/is/are"). */
export function isFormula(line: string): boolean {
  if (/\b(while|else|return|def|int)\b|==|::|\+\+/.test(line)) return false; // a program
  return /[≈≤≥]|['′]\(|\^|[A-Za-zα-ω)]_[({A-Za-z0-9]|[√∑∫Σ∏∂∇]|\b(sqrt|integral|lim)\b|\bsum\b.*[=(]|\[\[|[A-Za-zα-ω]['′]?\([^()\s]*\)\s*=|=.*\d|\d\s*=/.test(line);
}

/** A formula in the courses' notation. */
export function parsePlain(source: string): MathNode {
  let i = 0;
  const s = source;

  function matching(open: string, close: string): number {
    let depth = 0;
    for (let j = i; j < s.length; j += 1) {
      if (s[j] === open) depth += 1;
      else if (s[j] === close && --depth === 0) return j;
    }
    return -1;
  }

  function bracketed(open: string, close: string): MathNode | null {
    const end = matching(open, close);
    if (end < 0) return null;
    const of = parsePlain(s.slice(i + 1, end));
    i = end + 1;
    return { kind: "group", open, close, of };
  }

  function matrix(): MathNode | null {
    const end = matching("[", "]");
    if (end < 0) return null;
    const rows: MathNode[][] = [];
    let rest = s.slice(i + 1, end).trim();
    while (rest) {
      const one = /^\[([^[\]]*)\]\s*(?:,\s*|$)/.exec(rest);
      if (!one) return null;
      rows.push(one[1].split(",").map((cell) => parsePlain(cell.trim())));
      rest = rest.slice(one[0].length);
    }
    if (!rows.length || rows.some((r) => r.length !== rows[0].length)) return null;
    i = end + 1;
    return { kind: "matrix", rows, open: "[", close: "]" };
  }

  /** What `^` and `_` take: `(...)`, `{...}`, or a sign and one name or number. */
  function script(lowered = false): MathNode | null {
    if (s[i] === "(" || s[i] === "{") {
      const group = bracketed(s[i], s[i] === "(" ? ")" : "}");
      return group && group.kind === "group" ? group.of : null;
    }
    const simple = /^[-+−]?(?:\d+(?:\.\d+)?|[A-Za-zα-ω]+|\*)/.exec(s.slice(i));
    if (!simple) return null;
    i += simple[0].length;
    // e^w_j is e^(w_j), while s^2_x puts both on s.
    if (/[A-Za-zα-ω]$/.test(simple[0]) && s[i] === "_" && !lowered) {
      const from = i;
      i += 1;
      const low = script(true);
      if (low) return { kind: "script", base: text(GREEK[simple[0]] ?? simple[0]), sub: low };
      i = from;
    }
    const sign = /^[-−]/.test(simple[0]) ? "−" : "";
    const name = simple[0].replace(/^[-−]/, "");
    return text(sign + (GREEK[name] ?? (name === "inf" ? "∞" : name)));
  }

  function atom(): MathNode {
    const rest = s.slice(i);
    const program = /^`([^`]*)`/.exec(rest);
    if (program) {
      i += program[0].length;
      return text(program[1]);
    }
    if (/^\s/.test(rest)) {
      i += /^\s+/.exec(rest)![0].length;
      return text(" ");
    }
    const number = /^\d+(?:[.,]\d+)*/.exec(rest);
    if (number) {
      i += number[0].length;
      return text(number[0]);
    }
    const word = WORD.exec(rest);
    if (word) {
      i += word[0].length;
      if (word[0] === "sqrt") {
        const spaced = /^ ?(?=[(\w])/.exec(s.slice(i));
        if (spaced) {
          const from = i;
          i += spaced[0].length;
          if (s[i] === "(") {
            const group = bracketed("(", ")");
            if (group?.kind === "group") return { kind: "root", of: group.of };
          } else if (/^\w+/.test(s.slice(i))) return { kind: "root", of: atom() };
          i = from;
        }
        return text("√");
      }
      const sign = ACTS.test(s.slice(i)) ? SIGNS[word[0]] : undefined;
      const shown = sign ?? PLAIN_WORDS[word[0]] ?? word[0].replace(/'/g, "′");
      // `f(x)` is one thing: the brackets belong to the name.
      if (s[i] === "(" && !sign) {
        const group = bracketed("(", ")");
        if (group) return row([text(shown), group]);
      }
      return text(shown);
    }
    if (rest.startsWith("[[")) {
      const found = matrix();
      if (found) return found;
    }
    const open = s[i];
    if (open === "(" || open === "[" || open === "{") {
      const group = bracketed(open, open === "(" ? ")" : open === "[" ? "]" : "}");
      if (group) return group;
    }
    for (const [written, shown] of OPERATORS) {
      if (rest.startsWith(written)) {
        i += written.length;
        return text(shown);
      }
    }
    i += 1;
    const between = s[i - 2] === " " && s[i] === " ";
    if ((open === "*" || open === ".") && between) return text("·");
    // "L-smooth" is a word, "a-b" a subtraction.
    const hyphen = open === "-" && /[A-Za-z]$/.test(s.slice(0, i - 1)) && /^[a-z]{2}/.test(s.slice(i));
    return text(open === "-" && !hyphen ? "−" : open);
  }

  const items: MathNode[] = [];
  while (i < s.length) {
    const c = s[i];
    const last = items[items.length - 1];
    if ((c === "^" || c === "_") && last && toText(last).trim()) {
      const from = i;
      i += 1;
      const up = c === "^";
      const found = script(!up);
      if (found) {
        items.pop();
        const accent = !up && found.kind === "text" ? PLAIN_ACCENT[found.text] : undefined;
        const accented = accent ? withAccent(last, accent) : null;
        if (accented) {
          items.push(accented);
          continue;
        }
        // The scripts of `f(x)_i` sit on the whole; those of `x_i^2` on one letter.
        const onto = last.kind === "script" && (up ? !last.sup : !last.sub) ? last : { kind: "script" as const, base: last };
        items.push(up ? { ...onto, sup: found } : { ...onto, sub: found });
        continue;
      }
      i = from + 1;
      items.push(text(c));
      continue;
    }
    if (c === "/" && s[i + 1] !== "/") {
      // Stacked only when both sides are one thing each: then left to right says the same.
      const spaced = last?.kind === "text" && last.text === " ";
      const over = spaced ? items[items.length - 2] : last;
      const before = items.slice(0, items.length - (spaced ? 2 : 1)).filter((one) => toText(one) !== " ").pop();
      // `a b / c`: not stacked, or the line would sit under b alone.
      if (over && stackable(over) && !(before && isOperand(before))) {
        const from = i;
        i += 1;
        while (s[i] === " ") i += 1;
        let under = i < s.length ? atom() : text("");
        while (s[i] === "^" || s[i] === "_") {
          const up = s[i] === "^";
          i += 1;
          const found = script(!up);
          if (!found) break;
          const onto = under.kind === "script" && (up ? !under.sup : !under.sub) ? under : { kind: "script" as const, base: under };
          under = up ? { ...onto, sup: found } : { ...onto, sub: found };
        }
        // `1/2n` and `a/b/c`: what is meant is the writer's to say.
        if (stackable(under) && !/^[\w(/[]/.test(s.slice(i))) {
          if (spaced) items.pop();
          items.pop();
          items.push({ kind: "fraction", over: bare(over), under: bare(under) });
          continue;
        }
        i = from;
      }
      i += 1;
      items.push(text("/"));
      continue;
    }
    items.push(atom());
  }
  return row(items);
}

function stackable(node: MathNode): boolean {
  if (node.kind === "text") return /^\d[\d.,]*$|^[A-Za-zΑ-Ωα-ω∂∞]′*$/.test(node.text) || /^d[a-zθ]$/.test(node.text);
  if (node.kind === "group") return node.open === "(" && !/[,;]/.test(toText(node.of));
  if (node.kind === "row") return node.items.length === 2 && node.items[1].kind === "group";
  return node.kind === "script" ? stackable(node.base) : node.kind === "root";
}

/** Whether it multiplies what follows it, so a fraction after it would be read apart. */
function isOperand(node: MathNode): boolean {
  if (node.kind === "text") return /^[\d.]+$|^[A-Za-zα-ω]′*$/.test(node.text);
  if (node.kind === "script") return !/^[∑∏∫]|^(lim|max|min|argmax|argmin|log|E)$/.test(toText(node.base));
  return node.kind === "group" ? !/^\d+$|\//.test(toText(node.of)) : node.kind === "row" || node.kind === "root";
}

function withAccent(node: MathNode, accent: string): MathNode | null {
  if (node.kind === "script") {
    const base = withAccent(node.base, accent);
    return base && { ...node, base };
  }
  return node.kind === "text" && /^[A-Za-zα-ω]$/.test(node.text) ? text(node.text + accent) : null;
}

const bare = (node: MathNode): MathNode => (node.kind === "group" ? node.of : node);

// --- on one line -----------------------------------------------------------

/** The formula on a line, with the raised and lowered letters Unicode has. */
export function toText(node: MathNode): string {
  switch (node.kind) {
    case "text":
      return node.text;
    case "row":
      return node.items.map(toText).join("");
    case "group":
      return node.open + toText(node.of) + node.close;
    case "root": {
      const of = toText(node.of);
      return /^[\w.α-ω]$|^\d+$/.test(of) ? `√${of}` : `√(${of})`;
    }
    case "fraction":
      return `${enclosed(node.over)}/${enclosed(node.under)}`;
    case "matrix":
      return `${node.open}${node.rows.map((r) => r.map(toText).map((t) => t.trim()).join(", ")).join("; ")}${node.close}`;
    case "script": {
      const part = (of: MathNode | undefined, table: Record<string, string>, mark: string) => {
        if (!of) return "";
        const inner = toText(of).trim();
        return mapped(inner, table) ?? (/^([\wα-ω]+|[∞∗*⊤+†])$/.test(inner) ? mark + inner : `${mark}(${inner})`);
      };
      const primes = node.sup && /^[′*]+$/.test(toText(node.sup)) ? toText(node.sup) : null;
      return toText(node.base) + part(node.sub, SUB, "_") + (primes ?? part(node.sup, SUP, "^"));
    }
  }
}

function enclosed(node: MathNode): string {
  const inner = toText(node).trim();
  // One thing: a number, a letter with its scripts, a name, `f(x)`, a root of those.
  const one = /^√?(\d[\d.,]*|[A-Za-zα-ωΑ-Ω∂∞]+\d*[\u0300-\u030f′₀-ₜ⁰-₎²³¹ᵀ-ᵥʰ-ˣ]*)(\([^()]*\))?$/;
  return one.test(inner) ? inner : `(${inner})`;
}

// --- inside a sentence -----------------------------------------------------

/** "Write it as a power of two, such as 2^-10": there the notation is what is to be typed. */
const AS_TYPED = /\b(such as|in the form|like|write|type|escribe|como|de la forma)\s+`?\S{0,10}\^/i;
/** A program written out in a sentence, without code marks. */
const STATEMENTS = /[+-]=|\b(?:for|while|if|switch) \(|\bdo \{|\bwhile \w+ [<>]|\bdef \w+\(|\breturn\b[^.]*[([\]]|\bimport \w+|\w\([^()]*\);.*\w\([^()]*\);|\bvoid\b|\bint \w+ ?=|\w == \w/;
const POWER = /\^(\((?:[^()]|\([^()]*\))*\)|\{[^{}]*\}|[-−]?\d+(?![\d.]*\d)|[A-Za-zα-ω](?![A-Za-zα-ω0-9_]))/g;
const INDEX = /(^|\.\.|[^A-Za-z0-9_.])([A-Za-zα-ωΑ-Ω∑][\u0303-\u0304\u0302]?)_(\([^()]*\)|\{[^{}]*\}|\d{1,2}|[A-Za-z])(?![\w(])/g;

const MARKED = /(^|[^A-Za-z0-9_.])([A-Za-zα-ω])_(bar|hat|tilde)(?![A-Za-z0-9])/g;

function scripts(source: string): string {
  const signs = source
    .replace(/\bsum(?=_[({a-z])/g, "∑")
    .replace(/(_(?:\([^()]*\)|\{[^{}]*\}|[a-z0-9]))\^inf\b/g, "$1^∞")
    .replace(MARKED, (_, before: string, base: string, mark: string) => before + base + PLAIN_ACCENT[mark]);
  const powers = signs.replace(POWER, (whole, arg: string, at: number, all: string) => {
    const before = all.slice(0, at);
    // Something to raise, and not a tower: 2^2^n is 2^(2^n).
    if (!/[\wα-ωΑ-Ω)\]}'′Σℝℕℤ∂₀-₉]$/.test(before) || /\^[^\s^]*$/.test(before) || all[at + whole.length] === "^") return whole;
    const inner = arg.replace(/^[({]|[)}]$/g, "");
    return mapped(/^[({]/.test(arg) ? inner : arg, SUP) ?? whole;
  });
  return powers.replace(INDEX, (whole, before: string, base: string, arg: string) => {
    const low = mapped(arg.replace(/^[({]|[)}]$/g, ""), SUB);
    return low ? before + base + low : whole;
  });
}

/** A sentence of a course with its formulas raised and lowered: `x^2` is x², `a_n` is aₙ. */
export function typeset(sentence: string): string {
  if (!/[\^_<>]|!=|\+-|sqrt/.test(sentence) || AS_TYPED.test(sentence) || STATEMENTS.test(sentence)) return sentence;
  return scripts(sentence)
    .replace(/(^|[^\w.:])sqrt(?=\()/g, "$1√")
    .replace(/(^|[^\w.:])sqrt (?=\d)/g, "$1√")
    .replace(/ <= /g, " ≤ ")
    .replace(/ >= /g, " ≥ ")
    .replace(/ != /g, " ≠ ")
    .replace(/ \+- /g, " ± ")
    .replace(/ -> /g, " → ");
}

/** Marks of a program: such a span is shown as it is. */
const PROGRAM = /["'`;%#$\\]|::|\(\)|==|\+\+|&&|\|\||<<|>>|\*\*|:=|\+=|\b(return|def|self|int|let|const|for|if|import|print|std|auto|lambda)\b|[A-Za-z0-9]{2,}_[A-Za-z]|\w\.\w*[a-z]/;

/** The same for a `code` span, where courses write formulas too; a program is left alone. */
export function typesetCode(span: string): string {
  if (!/[\^_]/.test(span) || PROGRAM.test(span)) return span;
  return scripts(span).replace(/(^|\W)sqrt(?=\()/g, "$1√");
}
