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
  ldots: "…", dots: "…", cdots: "⋯", vdots: "⋮", ddots: "⋱", langle: "⟨", rangle: "⟩", lfloor: "⌊", rfloor: "⌋", lceil: "⌈", rceil: "⌉", lVert: "‖", rVert: "‖", Vert: "‖", lvert: "|", rvert: "|", vert: "|", prime: "′", dagger: "†", top: "⊤", bot: "⊥", hbar: "ℏ", ell: "ℓ", Re: "ℜ", Im: "ℑ", degree: "°", checkmark: "✓", square: "□", triangle: "△", Diamond: "◇", diamond: "⋄",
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
  /** Whether the last atom was an operator's name (`\cos`), which stands apart from its neighbours. */
  let named = false;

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
    // As TeX reads it: `\frac12` is 1 over 2, `x^23` is x² then 3.
    if (/[0-9]/.test(s[i] ?? "")) return text(s[i++]);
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
    const spaced = /\s$/.test(s.slice(0, i));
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
    if (name === "pmod") return text(`${spaced ? "" : " "}(mod ${toText(argument()).trim()})`);
    if (name === "operatorname") named = true;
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
    if (NAMED.has(name) || name === "bmod") return (named = true), text(name === "bmod" ? "mod" : name);
    // `\triangle ABC` is one name, △ABC, as TeX prints it.
    if (name === "triangle" || name === "angle") while (s[i] === " ") i += 1;
    if (name in TEX) return text(TEX[name]);
    if (/^[,;:! ]$/.test(name)) return text(name === "!" ? "" : " ");
    if (name === "|") return text("‖");
    return text(name); // \{ \} \% \_ and whatever this does not know
  }

  function until(...stops: string[]): MathNode {
    const items: MathNode[] = [];
    let afterName = false;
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
        // `20^\circ` is twenty degrees, not a ring raised.
        if (up && toText(script) === "∘") {
          items.push(base, text("°"));
          continue;
        }
        const onto = base.kind === "script" && (up ? !base.sup : !base.sub) ? base : { kind: "script" as const, base };
        items.push(up ? { ...onto, sup: script } : { ...onto, sub: script });
        continue;
      }
      named = false;
      const next = atom();
      if (!next) continue;
      // `x\cos x` is x cos x, and `\sin\theta` sin θ: a name never runs into a letter.
      const before = items.length ? toText(items[items.length - 1]) : "";
      if (named && /[\wα-ωΑ-Ω)′]$/.test(before)) items.push(text(" "));
      else if (afterName && next.kind === "text" && /^[\wα-ωΑ-Ω]/.test(next.text)) items.push(text(" "));
      items.push(next);
      afterName = named;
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
const ACTS = /^(_|\(| \(| [A-Za-zα-ω](?![A-Za-z])(?!\s[a-z]{2})| \d+\/)/;
const PLAIN_ACCENT: Record<string, string> = { bar: ACCENT.bar, hat: ACCENT.hat, tilde: ACCENT.tilde };
const WORD = /^[A-Za-zΑ-Ωα-ωℝℕℤℚℂ]+['′]*/;
/** A name of more letters with a number in it, `log1p`, `float64`, `atan2`: one name, never a
 * product of letters and a number. A Greek name and its number (`eta0`) are a letter and a number. */
const IDENTIFIER = /^([A-Za-z]{2,})(\d+[A-Za-z]*)(?![\wα-ω])/;
/** A number in e-notation, `1e-8`, `1.7e-7`: one number, the e no variable. */
const NUMBER = /^\d+(?:[.,]\d+)*(?:e[-−+]?\d+(?![\w.]))?/;

/** `=` between two things: not "(= no later than)". */
const RELATION = /[\w)!′'|] ?= ?[\w(|-]/;
/** A division between things, not words with a slash ("am/is/are", "plan/intention"). */
const DIVIDED = / \/ |[\w)!]\/\(|\)\/[\w(]|\bd\w\/d\w\b|(?<![\w])[A-Za-z0-9]\/[A-Za-z0-9](?![\w])/;

/** A word of English in a line: two letters or more that no sign stands beside, and that is not a
 * Greek letter, a sign's name, a function's name, a call or a name in capitals (`SE`, `TP`). In
 * "If n >= 2 then stop." "If", "then" and "stop" are; in `w <- w - eta grad L(w)` nothing is. */
function hasProse(line: string): boolean {
  for (const m of line.matchAll(/(?<![\w'′])[A-Za-z]{2,}(?![\w('′])/g)) {
    const word = m[0];
    if (word in GREEK || word in SIGNS || NAMED.has(word) || /^[A-Z]+$/.test(word)) continue;
    const before = line.slice(0, m.index).trimEnd();
    const after = line.slice(m.index + word.length).trimStart();
    if (!/[-=<>+*/^|~←→≤≥±·]$/.test(before) && !/^[-=<>+*/^_|~←→≤≥±·]/.test(after)) return true;
  }
  return false;
}

/** Whether a line is a formula, and not words that happen to hold a slash ("am/is/are"). */
export function isFormula(line: string): boolean {
  if (/\b(while|else|return|def|int)\b|==|::|\+\+/.test(line)) return false; // a program
  // "If n >= 2 then stop.", "Is A <= B always?": a sentence that holds a comparison.
  if (/<=|>=|<-/.test(line) && hasProse(line)) return false;
  // Signs between letters, in a line of few words: `z = (x - mu) / sigma`, `w <- w - alpha * g`, `||u||`.
  const words = (line.match(/[a-z]{4,}/g) ?? []).filter((w) => !(w in GREEK) && !(w in SIGNS)).length;
  if (words <= 3 && !/`|\bfor \(|[+-]=/.test(line)) {
    if (RELATION.test(line) && DIVIDED.test(line)) return true;
    if (/[\w)*] (?:<-|\+-|<=|>=) [\w(|]|\|\|\w[^|]*\|\|/.test(line)) return true;
  }
  return /[≈≤≥]|['′]\(|\^|\babs\([^()]*\) ?[<>=]|[A-Za-zα-ω)]_[({A-Za-z0-9]|[√∑∫Σ∏∂∇]|\b(sqrt|integral|lim)\b|\bsum\b.*[=(]|\[\[|[A-Za-zα-ω]['′]?\([^()\s]*\)\s*=|=.*\d|\d\s*=/.test(line);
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
    // |A| in 2^|A|: the size of a set, raised whole.
    const size = /^\|[^|\s]+\|/.exec(s.slice(i));
    if (size) {
      i += size[0].length;
      return text(size[0]);
    }
    const simple = /^[-+−]?(?:\d+(?:\.\d+)?|[A-Za-zα-ω]+|\*|∞)|^\+(?![\w(])/.exec(s.slice(i));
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
    // f(x)^g(x) raises g(x), not g alone: the call is one thing.
    const call = /^[A-Za-z]$/.test(name) && !lowered ? /^\([A-Za-z]\)/.exec(s.slice(i)) : null;
    if (call) i += call[0].length;
    return text(sign + (GREEK[name] ?? (name === "inf" ? "∞" : name)) + (call ? call[0] : ""));
  }

  function atom(): MathNode {
    const rest = s.slice(i);
    const program = /^`([^`]*)`/.exec(rest);
    if (program) {
      i += program[0].length;
      return text(program[1]);
    }
    if (/^\s/.test(rest)) {
      const gap = /^\s+/.exec(rest)![0];
      i += gap.length;
      // A wide gap between two formulas on a line (`Y = X W^T + b       G = dL/dY`) stays wide:
      // closed up, `b G` would read as a product.
      return text(gap.length >= 3 && i > gap.length && i < s.length ? "\u2003\u2003" : " ");
    }
    const number = NUMBER.exec(rest);
    if (number) {
      i += number[0].length;
      return text(number[0].replace(/e-/, "e−"));
    }
    const identifier = IDENTIFIER.exec(rest);
    const word = identifier && !(identifier[1] in GREEK) ? identifier : WORD.exec(rest);
    if (word) {
      const start = i;
      i += word[0].length;
      // `z* x SE`, `(m x n)`: x is times between a number or a starred value and what follows.
      if (word[0] === "x" && s[i] === " " && s[start - 1] === " ") {
        const left = s.slice(0, start);
        const right = s.slice(i);
        if ((/[\d*] $/.test(left) && /^ [\d(A-Za-z]/.test(right) && !/^ [A-Za-z]{2,} [A-Za-z]/.test(right)) || (/(^|\()[A-Za-z\d] $/.test(left) && /^ [A-Za-z\d](\)|$)/.test(right))) return text("×");
      }
      // `double integral of` is ∬, not the word "double" beside ∫.
      if (word[0] === "double" && s.startsWith(" integral of ", i)) {
        i += " integral of".length;
        return text("∬");
      }
      if (word[0] === "integral") {
        // `integral from a to b of f(x) dx` is ∫ with its bounds, `integral of` ∫ alone.
        const bounds = /^ from (\S+) to (\S+) of(?= )/.exec(s.slice(i));
        if (bounds) {
          i += bounds[0].length;
          return { kind: "script", base: text("∫"), sub: parsePlain(bounds[1]), sup: parsePlain(bounds[2]) };
        }
        if (s.startsWith(" of ", i)) {
          i += 3;
          return text("∫");
        }
      }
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
      // `abs(x)` is |x|.
      if (word[0] === "abs" && s[i] === "(") {
        const group = bracketed("(", ")");
        if (group?.kind === "group") return { ...group, open: "|", close: "|" };
      }
      const sign = ACTS.test(s.slice(i)) ? SIGNS[word[0]] : undefined;
      // `phi'(z)` is φ′(z): the primes do not hide the name.
      const primes = /['′]*$/.exec(word[0])![0];
      const bare = word[0].slice(0, word[0].length - primes.length);
      const shown = sign ?? (PLAIN_WORDS[bare] ? PLAIN_WORDS[bare] + primes : undefined)?.replace(/'/g, "′") ?? word[0].replace(/'/g, "′");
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

// --- drawn on lines ----------------------------------------------------------

/** The parts of a line, words one by one, so that a long one can wrap. A call, `log1p(x)`, is
 * one part: its bracket never goes to a line of its own. A bracket of words, "(the ratio test on
 * the terms)", wraps as the words do, when nothing in it is stacked. */
function pieces(node: MathNode): MathNode[] {
  if (node.kind === "group" && node.of.kind === "row" && !stacked(node.of) && node.of.items.some(isSpace)) {
    return [text(node.open), ...pieces(node.of), text(node.close)];
  }
  if (node.kind !== "row") return [node];
  if (node.items.length === 2 && node.items[0].kind === "text" && node.items[1].kind === "group") return [node];
  return node.items.flatMap(pieces);
}

/** Whether a fraction or a matrix of rows is in it: then its brackets grow, and stay one. */
function stacked(node: MathNode): boolean {
  switch (node.kind) {
    case "fraction":
      return true;
    case "matrix":
      return node.rows.length > 1;
    case "row":
      return node.items.some(stacked);
    case "group":
    case "root":
      return stacked(node.of);
    case "script":
      return stacked(node.base);
    default:
      return false;
  }
}

const SPACE = /^\s+$/;
/** A sign that stands between two things: it goes to the next line with what it acts on. */
const OPERATOR = /^[-−+±∓×·÷*/=≠≈≡∼≃≅∝<>≤≥≪≫→←↔⇒⇐⇔↦∈∉⊂⊆⊃⊇∪∩]$/;

/** The pieces in chunks that a line may not break inside: what stands between two spaces, with the
 * space after it, and a sign glued to the operand that follows it. So no line ends on `/` or `<`,
 * and none begins with a space. */
export function formulaChunks(node: MathNode): MathNode[][] {
  const items = pieces(node);
  const words: MathNode[][] = [];
  let word: MathNode[] = [];
  for (const item of items) {
    if (!isSpace(item) && word.length && !word.every(isSpace) && isSpace(word[word.length - 1])) {
      words.push(word);
      word = [];
    }
    word.push(item);
  }
  if (word.length) words.push(word);
  // A word that is a sign alone, or ends with one before its space, takes the next word with it.
  const out: MathNode[][] = [];
  for (const one of words) {
    const last = out[out.length - 1];
    if (last && endsWithOperator(last)) last.push(...one);
    else out.push([...one]);
  }
  return out;
}

const isSpace = (node: MathNode) => node.kind === "text" && SPACE.test(node.text);

function endsWithOperator(word: MathNode[]): boolean {
  const solid = word.filter((one) => !isSpace(one));
  const last = solid[solid.length - 1];
  if (last?.kind === "script") return ACTING.test(toText(last.base).trim());
  const sign = last?.kind === "text" ? last.text.trim() : "";
  return OPERATOR.test(sign) || ACTING.test(sign) || NAMED.has(sign);
}

/** A sign or a name that acts on what follows it: ∑ x, lim aₙ. */
const ACTING = /^(?:[∑∏∫∬∮√]|lim|max|min|sup|inf|argmax|argmin)$/;

/** A word of the text and not of the formula: "the ratio test", "converges", `float64`. A function's
 * name (`lim`, `sin`), a differential (`dx`) and a name in capitals (`TP`) are the formula's. */
export function isProseWord(value: string): boolean {
  if (!/^[A-Za-z][A-Za-z0-9'’-]*[A-Za-z0-9]$/.test(value)) return false;
  return !NAMED.has(value) && !/^(?:Var|Cov|sgn|tr|rank|diag)$/.test(value) && !/^d[A-Za-zθ]$/.test(value) && !/^[A-Z]+$/.test(value);
}

// --- on one line -----------------------------------------------------------

/** The fractions Unicode writes in one letter, as the screenshots' `(x − ½)²` does. */
const VULGAR: Record<string, string> = { "1/2": "½", "1/3": "⅓", "2/3": "⅔", "1/4": "¼", "3/4": "¾", "1/5": "⅕", "1/6": "⅙", "1/8": "⅛" };

/** The fractions of digits in a formula, as `3/4`. */
function digitFractions(node: MathNode): string[] {
  switch (node.kind) {
    case "fraction": {
      const own = `${toText(node.over).trim()}/${toText(node.under).trim()}`;
      return [...(/^\d+\/\d+$/.test(own) ? [own] : []), ...digitFractions(node.over), ...digitFractions(node.under)];
    }
    case "row":
      return node.items.flatMap(digitFractions);
    case "group":
    case "root":
      return digitFractions(node.of);
    case "script":
      return [node.base, node.sub, node.sup].flatMap((part) => (part ? digitFractions(part) : []));
    case "matrix":
      return node.rows.flat().flatMap(digitFractions);
    default:
      return [];
  }
}

/** The formula on a line, with the raised and lowered letters Unicode has. One style of fraction
 * in a formula: where one has no glyph (`5/8`), `3/4` beside it is written as it is too. */
export function toText(node: MathNode): string {
  return written(node, digitFractions(node).every((f) => f in VULGAR));
}

function written(node: MathNode, vulgar: boolean): string {
  const toText = (of: MathNode) => written(of, vulgar);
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
    case "fraction": {
      const glyph = vulgar ? VULGAR[`${toText(node.over).trim()}/${toText(node.under).trim()}`] : undefined;
      return glyph ?? `${enclosed(node.over, vulgar)}/${enclosed(node.under, vulgar)}`;
    }
    case "matrix":
      return `${node.open}${node.rows.map((r) => r.map(toText).map((t) => t.trim()).join(", ")).join("; ")}${node.close}`;
    case "script": {
      const part = (of: MathNode | undefined, table: Record<string, string>, mark: string) => {
        if (!of) return "";
        const inner = toText(of).trim();
        // Without brackets only what is one thing: `e^iπ` would read as e^i times π.
        return mapped(inner, table) ?? (/^(\d+|[A-Za-z]+|[α-ω]|[∞∗*⊤+†]|\|[^|]+\|)$/.test(inner) ? mark + inner : `${mark}(${inner})`);
      };
      const primes = node.sup && /^[′*]+$/.test(toText(node.sup)) ? toText(node.sup) : null;
      return toText(node.base) + part(node.sub, SUB, "_") + (primes ?? part(node.sup, SUP, "^"));
    }
  }
}

function enclosed(node: MathNode, vulgar: boolean): string {
  const inner = written(node, vulgar).trim();
  // One thing: a number, a letter with its scripts, a name, `f(x)`, a root of those.
  const one = /^√?(\d[\d.,]*|[A-Za-zα-ωΑ-Ω∂∞]+\d*[\u0300-\u030f′₀-ₜ⁰-₎²³¹ᵀ-ᵥʰ-ˣ]*)(\([^()]*\))?$/;
  return one.test(inner) ? inner : `(${inner})`;
}

// --- inside a sentence -----------------------------------------------------

/** "Give it as a power of 2, written like 2^-10": there the notation is what is to be typed, and
 * that one span is left as it is. English "like" is not on the list: "flattens out, like e^(-t)"
 * compares with a formula, it does not ask for one. Nor are "write A^k x0 term by term", "a
 * prime such as 2^61 - 1" and "de la forma M^T M": they show a formula, as printed.
 * "Type it like 2^-10" and "enter the result as 2^-10" ask the same with a few words between, in
 * one clause: no stop or comma between the verb and the span. */
const AS_TYPED = /\b(?:(?:written|typed|entered|escrit[oa]|teclead[oa]) (?:like|as|como)|(?:type|write|enter|teclea|escr[ií]bel[oa])(?:[ \t]+[^\s.,;:!?^`]+){0,3}?[ \t]+(?:like|as|como)|type|enter|teclea)\s+(`?\S{0,10}\^\S*)/gi;
/** "such as 2^-10" is what to type only where the sentence asks for the answer in a form. */
const AS_EXAMPLE = /\b(?:such as|for example|por ejemplo)\s+(`?\S{0,10}\^\S*)/gi;
const ANSWER_FORM = /\b(?:write|give|type|enter|answer) (?:it|the answer|your answer)\b|\b(?:escr[ií]bel[oa]|dal[oa])\b/i;
/** A program written out in a sentence, without code marks. "for (x - 1)^2" is English. */
const STATEMENTS = /[+-]=|\b(?:for|while|if|switch) \((?=[^)]*(?:;|\b(?:int|let|const|var|auto)\b|[<>!=]=|\w [<>] \w|\+\+| in \w))|\bdo \{|\bwhile \w+ [<>]|\bdef \w+\(|\breturn\b[^.]*[([\]]|\bimport \w+|\w\([^()]*\);.*\w\([^()]*\);|\bvoid\b|\bint \w+ ?=|\w == \w/;
const POWER = /\^(\((?:[^()]|\([^()]*\))*\)|\{[^{}]*\}|[-−]?\d+(?![\d.]*\d)|[-−]?[A-Za-zα-ω](?![A-Za-zα-ω0-9_])|\+(?![\w(]))/g;
/** What `x^...` ends with when the next `^` would raise a power: 2^2^n is 2^(2^n). */
const TOWER = /\^(?:\([^()]*\)|\{[^{}]*\}|[-−]?\d+|[-−]?[A-Za-zα-ω])$/;
const INDEX = /(^|\.\.|[^A-Za-z0-9_.])([A-Za-zα-ωΑ-Ω∑∫][\u0303-\u0304\u0302]?)_(\([^()]*\)|\{[^{}]*\}|\d{1,2}|[A-Za-z])(?![\w(])/g;

/** Two letters that are one name, not a product: a power of them is not raised. */
const NAMED_PAIR = /^(?:ln|lg|tg|pi|mu|nu|xi|Pr)$/;

const MARKED = /(^|[^A-Za-z0-9_.])([A-Za-zα-ω])_(bar|hat|tilde)(\d?)(?![A-Za-z0-9])/g;

function scripts(source: string): string {
  const signs = source
    .replace(/\bsum(?=_[({a-z])/g, "∑")
    .replace(/\bintegral(?=_[({a-z0-9])/g, "∫")
    .replace(/(_(?:\([^()]*\)|\{[^{}]*\}|[a-z0-9]))\^(?:inf|\(inf\)|\{inf\})(?![\w)}])/g, "$1^∞")
    // p_hat1 is p̂₁: the number is the sample's.
    .replace(MARKED, (_, before: string, base: string, mark: string, n: string) => before + base + PLAIN_ACCENT[mark] + (n ? SUB[n] : ""));
  const powers = signs.replace(POWER, (whole, arg: string, at: number, all: string) => {
    const before = all.slice(0, at);
    // Something to raise, and not a tower. Every power of `x^5/e^x` is raised.
    if (!/[\wα-ωΑ-Ω)\]}'′Σℝℕℤ∂₀-₉|‖]$/.test(before) || TOWER.test(before) || all[at + whole.length] === "^") return whole;
    const inner = /^[({]/.test(arg) ? arg.slice(1, -1) : arg;
    // Never a word raised letter by letter: e^(-lambda) is not e⁻ˡᵃᵐᵇᵈᵃ, nor e^(sin x) eˢⁱⁿˣ.
    // Two letters are a product (e^(kx), m^(ed)) unless they name something (ln, lg, pi).
    if ((inner.replace(/\s+/g, "").match(/[A-Za-z]{2,}/g) ?? []).some((run) => run.length > 2 || NAMED_PAIR.test(run))) return whole;
    return mapped(inner, SUP) ?? whole;
  });
  return powers.replace(INDEX, (whole, before: string, base: string, arg: string) => {
    const low = mapped(arg.replace(/^[({]|[)}]$/g, ""), SUB);
    return low ? before + base + low : whole;
  });
}

const GREEK_WORD = new RegExp(`(?<![A-Za-z0-9])(${Object.keys(GREEK).join("|")})(\\d*)(?![A-Za-z0-9])`, "g");
/** Beside these a Greek name is a letter: `lambda = 6`, `1 - alpha`, `cos(theta)`, `e^(-eta)`. */
const SIGN_AFTER = /^(?:['′]*[(^]|_(?:[A-Za-z0-9](?![A-Za-z0-9])|[({]|(?:bar|hat|tilde)(?![a-z]))| ?(?:[=<>≤≥≠≈±·×]|!=|\+-)| [*/] |\/[\d(]| [-−+] )/;
const SIGN_BEFORE = /(?:(?:[=<>≤≥≠≈±·×]|!=|\+-) ?| [*/] |[\d)]\/|[\w)] [-−+] |\([-−]|\^\(?[-−]?|(?<![A-Za-z0-9_])[A-Za-z]_)$/;

/** Greek names as letters, where a formula is around them; "machine epsilon" stays a name. */
/** A Greek name after the d of a derivative or a measure, `d/dmu`, `dL/dtheta`, `dr dtheta`: the
 * letter, as `d/dμ`. Not `dpi`, which is a word of its own. */
const D_GREEK = new RegExp(`(?<![A-Za-z0-9])d(${Object.keys(GREEK).filter((name) => name !== "pi").join("|")})(?![A-Za-z0-9])`, "g");

function greek(span: string): string {
  span = span.replace(D_GREEK, (_, name: string) => `d${GREEK[name]}`);
  // A name with a point after it or in quotes is a label: `beta.11`, `"alpha" < "beta"`.
  const labels = new Set([...span.matchAll(/(?<![A-Za-z0-9])([A-Za-z]+)(?=\.[A-Za-z0-9])|"([A-Za-z]+)"/g)].map((m) => m[1] ?? m[2]));
  return span.replace(GREEK_WORD, (whole, name: string, digits: string, at: number, all: string) => {
    // A label, or one part of a word: "chi-square", "chi-cuadrado".
    if (labels.has(name) || /^-[A-Za-zÀ-ÿ]/.test(all.slice(at + whole.length))) return whole;
    const before = all.slice(0, at);
    let after = all.slice(at + whole.length);
    // `tau_next` is one name: what stands after the whole of it says.
    const tail = /^_(?!(?:bar|hat|tilde)(?![a-z]))[A-Za-z]{2,}(?![\w(])/.exec(after);
    if (tail) after = after.slice(tail[0].length);
    const counted = /\d $/.test(before) && !/^ ?[A-Za-z]{2}/.test(after); // 2 sigma, 2 pi r
    if (/^=/.test(after) && /(?:\(|, )$/.test(before)) return whole; // a program's argument: f(alpha=0.1)
    // A bracket closed after it is a formula's, `Poisson(lambda)`, `(1 - alpha)`, unless a word
    // stands before the name: "(al crear la lambda)", "(a zero-argument lambda)"; `(mod phi)` is a formula's.
    const word = /([A-Za-zÀ-ÿ-]{2,}) $/.exec(before);
    const closed = (/^['′]*\)/.test(after) && !(word && !(word[1] in GREEK) && !NAMED.has(word[1]))) || (/[A-Za-z]\($/.test(before) && /^, ?\w/.test(after)); // Normal(mu, sigma)
    return SIGN_AFTER.test(after) || SIGN_BEFORE.test(before) || closed || counted ? GREEK[name] + digits : whole;
  });
}

const BOUND = (b: string) => b.replace(/^([-−+]?)inf(?:inity)?$/, "$1∞");
const bounded = (b: string) => (/^.$/u.test(b) ? b : `(${b})`);

/** The signs a formula is written with in ASCII, as the screenshots write them. */
function signs(span: string): string {
  return span
    .replace(/\|\|([^|\s](?:[^|]{0,30}[^|\s])?)\|\|/g, "‖$1‖")
    .replace(/‖_(\d{1,2}|[A-Za-z])(?![\w(])/g, (whole, low: string) => (mapped(low, SUB) ? "‖" + mapped(low, SUB) : whole))
    .replace(/\bintegral from (\S+) to (\S+) of (?=[^.;]*\bd[a-zθ]\b)/g, (_, a: string, b: string) => `∫_${bounded(BOUND(a))}^${bounded(BOUND(b))} `)
    .replace(/\bintegral of (?=[^.;]*\bd[a-zθ]\b)/g, "∫ ")
    // Short ends only: `a->b`, `x->0`, `1->2`; `node->next` is a program.
    .replace(/(?<=(?:^|[^\w-])[A-Za-z0-9]{1,2}|\))->(?=(?:[A-Za-z0-9]{1,2}|inf)(?![\w]))/g, "→")
    .replace(/ -> /g, " → ")
    .replace(/ <- /g, " ← ")
    .replace(/ => /g, " ⇒ ")
    .replace(/(→ ?[-−+]?)inf(?:inity)?\b/g, "$1∞");
}

/** Where `*` is a program's token and not times: a grammar (`T -> T * F`, `id * id`), three-address
 * code (`t1 = a * b`, `print w`), an operator alone (`x = 4 * ;`), the sign named in words ("the *
 * sits lower", "the precedence of * and /") and Python's `str * int`. */
const STAR_TOKEN = /\bid \* |\* id\b|(?:^|[\s(,:;])[A-Z]'? (?:->|→|=>|⇒|::=) |\bt\d+ = |\bprint [a-z0-9]{1,2}\b|\* *(?:[;)]|$)|\b(?:[Tt]he|of|[Ee]l|[Ll]a|de|del|un) \* |\b(?:str|int|float|list|tuple|bool) \* |\* (?:str|int|float|list|tuple|bool)\b/;

/** A star between two words of prose, "Then * to select": each has two letters or more and a
 * vowel, which a variable's name (`r`, `sy`, `b1`, `TP`) seldom has. There `*` is the key or the
 * sign spoken of, not times. */
const PROSE_STAR = /(?<=(?:^|[\s(])([A-Za-z][a-z]+)) \* (?=([A-Za-z][a-z]+)(?![\wα-ω(′']))/g;

/** Times and the dot product, written in ASCII between things. */
function products(span: string): string {
  if (STAR_TOKEN.test(span)) span = span.replace(/ \* /g, " \u0000 ");
  span = span.replace(PROSE_STAR, (star, left: string, right: string) => ([left, right].every((w) => /[aeiou]/i.test(w)) ? " \u0000 " : star));
  return span
    // × beside a number, as in 3 × 4 and 2 × k; · between letters, as in f(x) · g(x).
    .replace(/(?<=(?<![\wα-ω.])\d+(?:\.\d+)?[⁰¹²³⁴-⁹]*) \* | \* (?=\d)/g, " × ")
    // Between short names only: "evaluate * first" speaks of the sign.
    .replace(/(?<=(?:^|[\s(])[A-Za-zα-ωΑ-Ω][\wα-ω]{0,3}[\u0300-\u036f₀-₉ₐ-ₜᵢ-ᵥ′']*|[)⁰¹²³⁴-⁹‖|]) \* (?=[A-Za-zα-ωΑ-Ω‖|][\wα-ω]{0,3}(?![\wα-ω])|\()/g, " · ")
    .replace(/(?<=[\d⁰¹²³⁴-⁹]) x (?=[\d(])|(?<=\)) x (?=\d)/g, " × ")
    .replace(/\(([A-Za-z0-9]) x ([A-Za-z0-9])\)/g, "($1 × $2)")
    .replace(/(?<=(?<![\w])[A-Za-z][0-9₀-₉ᵢⱼₖₙ]?) \. (?=[A-Za-z(][0-9₀-₉]?(?![\w]))/g, " · ")
    .replace(/\u0000/g, "*");
}

/** A program in a sentence, by the words of one: there `*` and `lambda` are what they say. */
/** An index into an array, `a[i]`, `M[i][j]`, and not an expectation or a probability: `E[X]`,
 * `E_X[l(X, theta)]`, `P[A]`, `Var[X]`, where a formula is written. */
const CODE = /\b(?:SELECT|FROM|WHERE)\b| \/\/ |\blambda \w+:|\b(?:print|len|range|sizeof)\(|\b(?:const|let|var) \w+ =|\bfor \w+ in\b|==|(?<!(?:^|[^\w.])(?:E|P|Pr|Var|Cov|Corr|H)(?:_[A-Za-z0-9]{1,3})?)(?<=\w)\[|\]\s*\*|\w\.\w+\(|[A-Za-z]\w*_\w+\(|\w\([^()]*\);/;

/** "sum a_n", "sum 1/n^p", "sum x^n / 3^n": the sign, where a term follows for it to act on. "The
 * sum of", "sum to 1" and "normalised to sum 1" are words, and so is a sum that is named: "the
 * partial sum S_N", "its sum s_n" (a noun after an article, and a capital with its index). */
const SUM_OF = /(?<![\w-])(?<!\b(?:[Pp]artial|[Tt]he|[Aa]|[Ii]ts|[Ww]hose|[Oo]f|[Tt]his|[Tt]hat) )sum (?=(?![A-Z]_)[A-Za-zα-ω](?:_|\^|\/)|\d+\/|[A-Za-zα-ω]\/|\(-?1\)\^)/g;
/** `abs(x)` as |x| only where a formula is around it: before a comparison or after a sign. "Call
 * abs(x) in Python" speaks of a function. */
const ABS = /(?<=(?:^|[=<>≤≥≠+−*/(,] ?))abs\(([^()]*)\)|(?<![\w.])abs\(([^()]*)\)(?= ?(?:[<>=≤≥≠+−*/]|<=|>=))/g;

/** The pieces of a sentence, each with whether it is to be typeset. */
function typesetPieces(sentence: string): { text: string; shown: boolean }[] {
  if (STATEMENTS.test(sentence)) return [{ text: sentence, shown: false }];
  // A sentence that holds a program keeps its `*` and its names: only its powers are raised.
  const code = CODE.test(sentence);
  const one = (span: string) => {
    const raised = scripts(code ? span : signs(greek(span)).replace(SUM_OF, "∑ ").replace(ABS, (_, a?: string, b?: string) => `|${a ?? b}|`))
      .replace(/(^|[^\w.:])sqrt(?=\()/g, "$1√")
      .replace(/(^|[^\w.:])sqrt (?=\d)/g, "$1√")
      .replace(/ <= /g, " ≤ ")
      .replace(/ >= /g, " ≥ ")
      .replace(/ != /g, " ≠ ")
      .replace(/ \+- /g, " ± ")
      .replace(/ -> /g, " → ");
    return code ? raised : products(raised);
  };
  // What is to be typed is left as it is, and only that.
  const out: { text: string; shown: boolean }[] = [];
  let last = 0;
  const typed = [...sentence.matchAll(AS_TYPED), ...(ANSWER_FORM.test(sentence) ? sentence.matchAll(AS_EXAMPLE) : [])].sort((a, b) => a.index - b.index);
  for (const match of typed) {
    if (match.index < last) continue;
    const end = match.index + match[0].length;
    const from = end - match[1].length;
    out.push({ text: one(sentence.slice(last, from)), shown: !code }, { text: match[1], shown: false });
    last = end;
  }
  out.push({ text: one(sentence.slice(last)), shown: !code });
  return out;
}

/** A sentence of a course with its formulas as they are printed: `x^2` is x², `a_n` is aₙ,
 * `lambda = 6` is λ = 6, `3 * 4` is 3 × 4. Only where a formula is: a name stays a name. */
export function typeset(sentence: string): string {
  return typesetPieces(sentence)
    .map((piece) => piece.text)
    .join("");
}

/** A script Unicode has no letter for, left on the line by `typeset`: `S_N`, `∑ₙ₌₀^∞`, `e^(-x^2)`,
 * `lim_(x→a)`. A base (one letter, a number, a big sign or a limit's name) and its scripts, each
 * a bracket, ∞, a number or one or two letters. Not `user_id`, `t_last`, `self.a_b`. */
const LOWERED = `[${Object.values(SUB).join("")}]`;
const RAISED = `[${Object.values(SUP).join("")}]`;
const LEFT_SCRIPT = new RegExp(
  `(?<![\\w.′'\\\\])(?:[A-Za-zα-ωΑ-Ω]|(?<!(?:Section|Chapter|§) ?)\\d+|[∑∏∫∬]|lim|max|min|sup|inf)(?:${LOWERED}|${RAISED})*` +
    `(?:[_^](?:\\((?:[^()]|\\([^()]*\\))*\\)|\\{[^{}]*\\}|∞|[-−]?\\d+(?:\\.\\d+)?(?![\\w.(])|[-−]?[A-Za-zα-ω]{1,2}(?![\\w(])))+`,
  "g",
);

const UNSUB = Object.fromEntries(Object.entries(SUB).map(([c, low]) => [low, c]));
const UNSUP = Object.fromEntries(Object.entries(SUP).map(([c, high]) => [high, c]));

/** A token as `parsePlain` reads it: its small letters written as scripts again. */
function unscripted(token: string): string {
  return token
    .replace(new RegExp(`${LOWERED}+`, "g"), (run) => `_(${[...run].map((c) => UNSUB[c]).join("")})`)
    .replace(new RegExp(`${RAISED}+`, "g"), (run) => `^(${[...run].map((c) => UNSUP[c]).join("")})`);
}

/** What a screen reader says of a sentence: as `typesetParts` draws it, a drawn formula in its words
 * on a line (`S_N`, `∑ₙ₌₀^∞`), in its place. */
export function spokenTypeset(sentence: string): string {
  return typesetParts(sentence)
    .map((part) => (typeof part === "string" ? part : toText(part)))
    .join("");
}

/** A sentence as `typeset` writes it, with the formulas Unicode cannot write on a line (`S_N`,
 * `∑ₙ₌₀^∞`, `e^(-x^2)`) as trees to be drawn in two dimensions. */
export function typesetParts(sentence: string): (string | MathNode)[] {
  const parts: (string | MathNode)[] = [];
  const add = (piece: string | MathNode) => {
    if (typeof piece === "string" && typeof parts[parts.length - 1] === "string") parts[parts.length - 1] += piece;
    else if (piece !== "") parts.push(piece);
  };
  for (const piece of typesetPieces(sentence)) {
    if (!piece.shown) {
      add(piece.text);
      continue;
    }
    let last = 0;
    for (const match of piece.text.matchAll(LEFT_SCRIPT)) {
      // A tower, 2^2^n, is the writer's to say: never (2²)ⁿ.
      if ((match[0].replace(/\([^()]*\)|\{[^{}]*\}/g, "").match(/\^/g) ?? []).length > 1) continue;
      add(piece.text.slice(last, match.index));
      add(parsePlain(unscripted(match[0])));
      last = match.index + match[0].length;
    }
    add(piece.text.slice(last));
  }
  return parts;
}

/** Marks of a program: such a span is shown as it is. */
const PROGRAM = /["'`;%#$\\]|::|\(\)|==|\+\+|&&|\|\||<<|>>|\*\*|:=|\+=|\b(return|def|self|int|let|const|for|if|import|print|std|auto|lambda)\b|[A-Za-z0-9]{2,}_[A-Za-z]|\w\.\w*[a-z]/;

/** What a program writes and a formula does not: a spaced `^` (exclusive or), `&`, braces, a name of
 * a program (`lastEnd`, `lo = mid + 1`). */
const NOT_MATHS = /\s\^\s|&|(?<![_^])\{|[a-z][A-Z]|^[A-Za-z]{2,}\w* = |->\w{3,}|::=|^[<>=]|\d+\.\d+\.\d|[A-Za-z]{2,}\d+[a-z]|_(?!(?:bar|hat|tilde)\b)[A-Za-z]{2,}|^-|\b[A-Z]{3,}\b/;
/** What only a formula writes: a script, an arrow to a limit, `abs(x)`, a comparison. */
const MATHS_MARK = /(?<![\w.])[A-Za-zα-ω]_[\w({]|\)_[\w({]|[\w)]\^[\w(+-]|->|\babs\(|[<>]=|\b(?:sqrt|lim|sum_)/;

/** Whether a line holds a sign only a formula writes (`MATHS_MARK`): a script, an arrow, `abs(x)`,
 * `<=`, `sqrt`. `x = 1` and `0.1 + 0.2 = 0.3` hold none: a program's as much as a formula's. */
export function hasMathsMark(line: string): boolean {
  return MATHS_MARK.test(line);
}

/** Whether a `code` span is a formula, to be drawn as one and not as code: `a_n = (2n + 1) / (n + 3)
 * -> 2`, `abs(r) < 1`. A program stays code. */
export function isFormulaCode(span: string): boolean {
  if (PROGRAM.test(span) || STATEMENTS.test(span) || CODE.test(span) || NOT_MATHS.test(span)) return false;
  // A name alone, `a_b`, `x_i`, is a program's as much as a formula's: it stays code.
  if (/^[A-Za-z]\w*$/.test(span)) return false;
  // `i <= n`, `lo <= hi`, `t1 = t1 -> t2`: names compared or mapped, and nothing of a formula's.
  const operands = span.split(/\s*(?:<=|>=|->|=|<|>)\s*/);
  if (operands.length > 1 && operands.every((one) => /^(?:[A-Za-z]\w*|\d+(?:\.\d+)?)$/.test(one.trim()))) return false;
  return MATHS_MARK.test(span) && isFormula(span);
}

/** The same for a `code` span, where courses write formulas too; a program is left alone. */
export function typesetCode(span: string): string {
  if (isFormulaCode(span)) return typeset(span);
  if (!/[\^_]/.test(span) || PROGRAM.test(span)) return span;
  return scripts(span).replace(/(^|\W)sqrt(?=\()/g, "$1√");
}

// --- a maths course's code -------------------------------------------------

/** What only a program writes, in a maths course's code: such a span stays code. A prime (`f'(x)`)
 * and `!=` are a formula's; `x += 1`, `-7 % 2`, `all([])`, `np.linalg.solve`, a file are not. */
const MATHS_PROGRAM = /["`$\\]|::|\(\)|==|\+\+|&&|\*\*|:=|(?<![=<>!/])[+\-*/|]=(?![=>])|%|\[\[|\(\[|\[\]|\b(?:return|def|self|import|print|True|False|None|np|torch|len|range|elif)\b|\blambda \w+:|\w\.\w{2,}\(|^\S+\.(?:md|json|py|csv|txt|ya?ml)$|\bfor \w+ in\b/;
/** A span of a program in a maths course: a string in single quotes (`float('inf')`; not a prime,
 * `f'(x)`), a dot between words (`list.append`), a shell's command (`git commit`, `cd /tmp`). */
const SPAN_PROGRAM = /(?<![A-Za-z0-9)\]'′])'[^'\s]*'|[A-Za-z]{2,}\.[A-Za-z]{2,}|^(?:git|cd|ls|mkdir|rm|cp|mv|cat|echo|pip|npm|npx|python3?|make|sudo|grep|curl|uv)\b/;

/** A program's name in snake case, `tests_pass`, `log_loss`; not `sum_j`, `x_bar`, `theta_new`. */
const SNAKE = /(?<![\w.])([A-Za-z][A-Za-z0-9]+)_(?!(?:bar|hat|tilde)\b)[A-Za-z]{2,}/g;
const OPERATOR_NAMES = new Set(["sum", "prod", "lim", "max", "min", "arg", "argmax", "argmin", "integral", "sup", "inf"]);

/** Whether a `code` span of a maths course is a formula. There nearly every one is: `a_n -> 0`,
 * `p <= 1`, `R = inf`, `sum n x^(n - 1)`. A program (`np.linalg.solve(A, b)`, `x += 1`), a file
 * and a name of more letters (`arcsin`, `UNION`, `inf`) stay code; a letter and a Greek name do not. */
export function isMathsCode(span: string): boolean {
  const s = span.trim();
  if (!s || MATHS_PROGRAM.test(s) || STATEMENTS.test(s)) return false;
  for (const m of s.matchAll(SNAKE)) if (!(m[1] in GREEK) && !OPERATOR_NAMES.has(m[1])) return false;
  if (SPAN_PROGRAM.test(s)) return false;
  // A call of a program's function on a program's names: `sorted(xs)`; not `sigma(z)`, `det(A)`.
  const call = /^([a-z][a-z_]{2,})\(([^()]*)\)$/.exec(s);
  if (call && !NAMED.has(call[1]) && !(call[1] in GREEK) && /(?<![\w.])[A-Za-z_]{2,}(?![\w(])/.test(call[2]) && !/^(?:inf|infinity)$/.test(call[2].trim())) return false;
  // `inf` alone is as often a program's value (a float's) as infinity: it stays code.
  if (/^[A-Za-z]+$/.test(s)) return s.length === 1 || s in GREEK;
  return true;
}

/** A sum's sign before its term: "sum 1/n^p", "sum n x^(n - 1)", "sum b_n converges". "The sum
 * of", "sum over paths" and "a partial sum" are words. */
const MATHS_SUM = /(?<![\w-])(?<!\b(?:[Pp]artial|[Tt]he|[Aa]|[Ii]ts|[Ww]hose|[Oo]f|[Tt]his|[Tt]hat) )sum (?!(?:of|over|to|is|are|and|or|the|a|an|for|in|with)\b)(?=[\w(α-ω∞])/g;

/** A maths course's code as its formulas are written to be read, ready for `typeset`: the signs a
 * sentence would leave as words, since there they are signs. `abs(x)` is |x|, `inf` after a
 * relation, an arrow or a bracket (`R = inf`, `x -> inf`, `(-inf, 0]`) ∞, `sum a_n` ∑ aₙ, `<=` ≤
 * with or without spaces, `~` ≈. */
export function mathsSource(span: string): string {
  // A Greek name alone is its letter: `eta`, `lambda2`.
  const alone = /^\s*([A-Za-z]+)(\d*)\s*$/.exec(span);
  if (alone && alone[1] in GREEK) return GREEK[alone[1]] + alone[2];
  return span
    .replace(/=\/=>/g, "⇏")
    .replace(/<=>/g, "⇔")
    .replace(/<->/g, "↔")
    .replace(/\|->/g, "↦")
    .replace(/\.\.\./g, "…")
    .replace(/\+-/g, "±")
    .replace(/(?<![\w.|])abs\(((?:[^()]|\([^()]*\))*)\)/g, "|$1|")
    .replace(/([_^])([-−+]?)inf(?:inity)?(?![\w(])/g, (_, mark: string, sign: string) => (sign ? `${mark}(${sign === "+" ? "+" : "−"}∞)` : `${mark}∞`))
    .replace(/(?<=(?:[=<>≤≥(,±]|->|→) ?[-−+]?)inf(?:inity)?(?![\w(])/g, "∞")
    .replace(MATHS_SUM, "∑ ")
    .replace(/(?<![\w-])integral (?!(?:of|from|over|is|are|and|the|a|an|to)\b)(?=[\w(])/g, "∫ ")
    .replace(/(?<![\w-])grad (?=[A-Za-zα-ω])/g, "∇")
    .replace(/(?<!<)<=(?!>)/g, "≤")
    .replace(/>=/g, "≥")
    .replace(/!=(?!=)/g, "≠")
    .replace(/(?<![<=])=>/g, "⇒")
    .replace(/(?<!<)->/g, "→")
    .replace(/<-(?![>-])/g, "←")
    .replace(/ ~ /g, " ≈ ")
    // The indices a sentence leaves (a name's, there): `T_3(x)`, `L_j(x)`, `4x_1`, `a_ij`.
    .replace(/(?<![A-Za-z_.])(\d*)([A-Za-z])_(\d{1,2}|[a-z]{1,2})(?![A-Za-z0-9_^])/g, (whole, times: string, base: string, index: string, at: number, all: string) => {
      const low = mapped(index, SUB);
      return low && (times || all[at + whole.length] === "(" || /^[a-z]{2}$/.test(index)) ? times + base + low : whole;
    });
}
