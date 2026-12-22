/* A code block of a maths course, or one whose every line is a formula, as its formulas are read:
 * `e_{n+1} ~ r e_n` is eₙ₊₁ ≈ r eₙ, `sum 1/n^p` is ∑ 1/nᵖ. How it is laid out is kept: lines stay
 * lines; columns lined up in the source (the Maclaurin series, their ranges) stay a table, whose
 * widest column wraps so that none is cut off; a matrix drawn in brackets keeps its letters lined
 * up. A program stays code. Pure functions, no React. */

import { hasMathsMark, isFormula, mathsSource, spokenTypeset, typeset } from "./math";

export type MathsCell = { text: string; column: number; span: number };
export type MathsBlock =
  /** One line each, indented as written; a wide gap inside a line stays a gap. */
  | { kind: "lines"; lines: { indent: number; text: string }[] }
  /** Columns: each row's cells, a cell spanning the columns up to the next one. `flexible` is the
   * column that wraps. */
  | { kind: "table"; columns: number; flexible: number; rows: MathsCell[][] }
  /** A matrix in brackets: monospaced, every part where it was. */
  | { kind: "aligned"; lines: string[] };

/** A line of a program: one makes the block code. A shell's prompt (`$ ls`), SQL, a line that is
 * one call of a program's function (`print(b)`, `mean(x)`; not `det(A)`), Python's words, a
 * statement ended by `;` (not a sentence of words that is). */
const PROGRAM_LINE = /\bnp\.|\bdef |\bimport |\bprint\(|\breturn\b|==|\+=|-=|\|=|[=()].*;\s*$|^\s*(?:for|while|if|else|elif)\b.*:\s*$|^\s*\$ |\b(?:SELECT|FROM)\b|^\s*(?!(?:sin|cos|tan|log|ln|exp|det|dim|rank|gcd|lcm|max|min|lim|sqrt|abs)\()[A-Za-z_]\w+(?:\.\w+)*\([^()]*\)\s*$/;
/** A row of a matrix drawn in brackets: `[ 1  2 ]`, `    [ x_2 ]`. */
const MATRIX_ROW = /\[[^\]\n]*\S {2,}\S[^\]\n]*\]|^\s*\[ [^\]]*\]/;

/** Where each wide gap of a line ends: the column its next part starts at. */
function gapEnds(line: string): number[] {
  return [...line.matchAll(/(?<=\S) {2,}(?=\S)/g)].map((m) => m.index + m[0].length);
}

/** A line's parts, between its wide gaps. */
function partsOf(line: string): string[] {
  return line.trim().split(/ {2,}/);
}

/** The width a monospaced line takes: a combining accent takes none. */
function width(text: string): number {
  return [...text.replace(/[\u0300-\u036f\u20d7]/g, "")].length;
}

/** A matrix's line with its formulas typeset, each bracket and each part between wide gaps
 * starting at the column it started at; a part grown too long for its place pushes the next on. */
function alignedLine(line: string): string {
  let out = "";
  for (const m of line.matchAll(/[[\]]|[^\s[\]]+(?: [^\s[\]]+)*/g)) {
    const at = m.index;
    const now = width(out);
    out += now < at ? " ".repeat(at - now) : now && line[at - 1] === " " ? " " : "";
    out += /^[[\]]$/.test(m[0]) ? m[0] : typeset(mathsSource(m[0]));
  }
  return out;
}

/** The block as maths, or null where it stays code: any line of a program, or (outside a maths
 * course) any line that is not plainly a formula. `maths`: the text is a maths course's. */
export function mathsBlock(text: string, maths: boolean): MathsBlock | null {
  const lines = text.split("\n").map((line) => line.replace(/\s+$/, ""));
  while (lines.length && !lines[0].trim()) lines.shift();
  while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
  const body = lines.filter((line) => line.trim());
  if (!body.length) return null;
  if (body.some((line) => PROGRAM_LINE.test(line))) return null;
  // Outside a maths course a line must hold a sign only a formula writes: `x = 1`, `count = 0`
  // and `0.1 + 0.2 = 0.30000000000000004` are a program's as much as a formula's.
  if (!maths && !body.every((line) => hasMathsMark(line) && partsOf(line).every((part) => isFormula(part)))) return null;
  if (body.some((line) => MATRIX_ROW.test(line))) return { kind: "aligned", lines: lines.map(alignedLine) };

  // Columns: where a part starts in two lines or more.
  const counts = new Map<number, number>();
  for (const line of body) for (const end of new Set(gapEnds(line))) counts.set(end, (counts.get(end) ?? 0) + 1);
  const starts = [...counts].filter(([, n]) => n >= 2).map(([at]) => at).sort((a, b) => a - b);
  if (!starts.length) {
    return {
      kind: "lines",
      lines: lines.map((line) => ({ indent: line.length - line.trimStart().length, text: mathsSource(line.trim()).replace(/ {2,}/g, "\u2003") })),
    };
  }
  const columns = [0, ...starts];
  const rows = body.map((line) => {
    const ends = new Set(gapEnds(line));
    const indent = line.length - line.trimStart().length;
    const bounds = [indent, ...starts.filter((at) => at > indent && ends.has(at))];
    const cells = bounds.map((from, i) => ({
      text: mathsSource(line.slice(from, bounds[i + 1] ?? line.length).trim()).replace(/ {2,}/g, "\u2003"),
      column: columns.filter((at) => at <= from).length - 1,
      span: 0,
    }));
    cells.forEach((cell, i) => (cell.span = (cells[i + 1]?.column ?? columns.length) - cell.column));
    return cells;
  });
  // The column that wraps: the one with the most to say.
  const said = columns.map((_, c) => rows.reduce((sum, row) => sum + row.filter((cell) => cell.column === c && cell.span === 1).reduce((n, cell) => n + cell.text.length, 0), 0));
  return { kind: "table", columns: columns.length, flexible: said.indexOf(Math.max(...said)), rows };
}

/** What a screen reader says of the block: each line, its parts apart. */
export function spokenBlock(block: MathsBlock): string {
  switch (block.kind) {
    case "lines":
      return block.lines.map((line) => spokenTypeset(line.text)).filter(Boolean).join(". ");
    case "table":
      return block.rows.map((row) => row.map((cell) => spokenTypeset(cell.text)).join(", ")).join(". ");
    case "aligned":
      return block.lines.map((line) => line.trim().replace(/\s{2,}/g, ", ")).filter(Boolean).join(". ");
  }
}
