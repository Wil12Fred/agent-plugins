/* Markdown for a chat and for a book: headings, paragraphs, lists, tables, quotes, fenced code;
 * strong, emphasis, strikethrough, code, links; and formulas between `$...$`, `$$...$$`,
 * `\\(...\\)` and `\\[...\\]`, as a model writes them. Not CommonMark: a reader this size can be
 * tested line by line. What is not understood is shown as it was written.
 *
 * In a chat a line break is kept; a book is written in wrapped lines, which are joined
 * (`{ wrapped: true }`). Pure functions, no React. */

import { isFormulaCode, isMathsCode, mathsSource, parseTex, spokenTypeset, toText, typesetParts } from "./math";

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "strong" | "em" | "strike"; children: Inline[] }
  | { kind: "code"; text: string }
  | { kind: "math"; tex: string }
  | { kind: "link"; href: string; children: Inline[] };

export type Block =
  | { kind: "heading"; level: number; anchor: string | null; content: Inline[] }
  | { kind: "paragraph"; content: Inline[] }
  | { kind: "list"; ordered: boolean; items: { depth: number; mark: string; content: Inline[] }[] }
  | { kind: "table"; head: Inline[][]; rows: Inline[][][] }
  | { kind: "quote"; content: Inline[] }
  | { kind: "code"; language: string; text: string }
  | { kind: "math"; tex: string }
  /** A picture alone on its line. Whether it is fetched is for the app to say (`ChatMedia`). */
  | { kind: "image"; alt: string; url: string }
  | { kind: "rule" };

const FENCE = /^(\s*)(`{3,}|~{3,})\s*([^\s`]*)/;
const ANCHOR = /<a id="([^"]*)"><\/a>\s*/;
const LIST = /^(\s*)(?:[-*+]|(\d+)[.)])\s+(.*)$/;
const MATH_BLOCK = /^\s*(\$\$|\\\[)/;
/** `$...$` is a formula only when it reads as one: "$5 and $10" are prices. */
const MATH = /^\$(?![\s$])((?:[^$\\\n]|\\[\s\S])*?[^\s\\])\$(?!\d)/;
const TASK = /^\[([ xX])\]\s+/;
const TABLE_RULE = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

const IMAGE = /^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/;

/** The picture a line is, when it is nothing else. */
function imageOf(line: string): { alt: string; url: string } | null {
  const trimmed = line.trim();
  const found = IMAGE.exec(trimmed);
  return found && found[0] === trimmed && ADDRESS.test(found[2]) ? { alt: found[1].trim(), url: found[2] } : null;
}

/** Split a document into blocks. */
export function parseBlocks(markdown: string, { wrapped = false }: { wrapped?: boolean } = {}): Block[] {
  const joint = wrapped ? " " : "\n";
  const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }
    const fence = FENCE.exec(line);
    if (fence) {
      const body: string[] = [];
      i += 1;
      // A fence still open is an answer still arriving: its lines are code already.
      while (i < lines.length && !lines[i].trimStart().startsWith(fence[2])) {
        body.push(lines[i].startsWith(fence[1]) ? lines[i].slice(fence[1].length) : lines[i]);
        i += 1;
      }
      i += 1;
      blocks.push({ kind: "code", language: fence[3], text: body.join("\n") });
      continue;
    }
    const formula = MATH_BLOCK.exec(line);
    if (formula) {
      const close = formula[1] === "$$" ? "$$" : "\\]";
      const body: string[] = [];
      let rest = line.slice(line.indexOf(formula[1]) + 2);
      // As a fence: one still open is an answer still arriving.
      while (!rest.includes(close) && i + 1 < lines.length) {
        body.push(rest);
        rest = lines[++i];
      }
      const end = rest.indexOf(close);
      body.push(end < 0 ? rest : rest.slice(0, end));
      blocks.push({ kind: "math", tex: body.join("\n").trim() });
      // What follows on the same line is read as its own.
      const after = end < 0 ? "" : rest.slice(end + 2).trim();
      if (after && after !== ".") lines[i] = after;
      else i += 1;
      continue;
    }
    const image = imageOf(line);
    if (image) {
      blocks.push({ kind: "image", ...image });
      i += 1;
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      const anchored = ANCHOR.exec(heading[2]);
      blocks.push({
        kind: "heading",
        level: heading[1].length,
        anchor: anchored ? anchored[1] : null,
        content: parseInline(heading[2].replace(ANCHOR, "").replace(/\s+#+\s*$/, "").trim()),
      });
      i += 1;
      continue;
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) {
      blocks.push({ kind: "rule" });
      i += 1;
      continue;
    }
    if (line.trimStart().startsWith("|") && i + 1 < lines.length && TABLE_RULE.test(lines[i + 1].trim())) {
      const head = cells(line);
      const rows: Inline[][][] = [];
      i += 2;
      while (i < lines.length && lines[i].trimStart().startsWith("|")) rows.push(cells(lines[i++]));
      blocks.push({ kind: "table", head, rows });
      continue;
    }
    if (line.trimStart().startsWith(">")) {
      const body: string[] = [];
      while (i < lines.length && lines[i].trimStart().startsWith(">")) {
        body.push(lines[i++].trimStart().replace(/^>\s?/, ""));
      }
      blocks.push({ kind: "quote", content: parseInline(body.join(joint).trim()) });
      continue;
    }
    // Code as a book indents it: lines apart from the text, further in than a list's own.
    const inside = wrapped && /^ {2,}\S/.test(line) && !LIST.test(line) ? indented(lines, i, blocks[blocks.length - 1]?.kind === "list" ? 4 : 2) : null;
    if (inside) {
      blocks.push({ kind: "code", language: "", text: inside.text });
      i = inside.next;
      continue;
    }
    const first = LIST.exec(line);
    if (first) {
      const ordered = first[2] !== undefined;
      const items: { depth: number; mark: string; content: string }[] = [];
      while (i < lines.length && lines[i].trim()) {
        const item = LIST.exec(lines[i]);
        if (item) {
          const task = TASK.exec(item[3]);
          const mark = task ? (task[1] === " " ? "☐" : "☑") : item[2] !== undefined ? `${item[2]}.` : "•";
          items.push({ depth: Math.floor(item[1].length / 2), mark, content: item[3].replace(TASK, "") });
        } else if (FENCE.test(lines[i])) {
          break;
        } else if (items.length && /^\s+/.test(lines[i])) {
          items[items.length - 1].content += ` ${lines[i].trim()}`;
        } else {
          break;
        }
        i += 1;
      }
      blocks.push({
        kind: "list",
        ordered,
        items: items.map((item) => ({ depth: item.depth, mark: item.mark, content: parseInline(item.content) })),
      });
      continue;
    }
    // The first line always belongs: a `|` that opens no table must not stop the reader here.
    const body: string[] = [lines[i++].trim()];
    while (i < lines.length && lines[i].trim() && !startsBlock(lines, i, wrapped)) body.push(lines[i++].trim());
    blocks.push({ kind: "paragraph", content: parseInline(body.join(joint)) });
  }
  // A book parts its sections with rules: one at the end of a piece cut out of it parts nothing.
  while (wrapped && blocks[blocks.length - 1]?.kind === "rule") blocks.pop();
  while (wrapped && blocks[0]?.kind === "rule") blocks.shift();
  return blocks;
}

/** The lines from `from` on that are indented by `least` or more, with the empty ones between
 * them, and what they say without the indent. */
function indented(lines: string[], from: number, least: number): { text: string; next: number } | null {
  const deep = (line: string) => /^ */.exec(line)![0].length;
  if (deep(lines[from]) < least) return null;
  let next = from;
  while (next < lines.length && (!lines[next].trim() || deep(lines[next]) >= least)) next += 1;
  while (!lines[next - 1].trim()) next -= 1;
  const body = lines.slice(from, next);
  const edge = Math.min(...body.filter((line) => line.trim()).map(deep));
  return { text: body.map((line) => line.slice(edge)).join("\n"), next };
}

function startsBlock(lines: string[], i: number, wrapped: boolean): boolean {
  const line = lines[i];
  // In wrapped prose a line may begin with "70. " or "- " by chance: a list there comes after a
  // line that announces it, or goes on from one item to the next.
  const list = LIST.exec(line);
  const listed = list && (!wrapped || /:$/.test(lines[i - 1].trim()) || (list[2] === "1" && i + 1 < lines.length && LIST.test(lines[i + 1])) || (list[2] === undefined && i + 1 < lines.length && LIST.test(lines[i + 1])));
  return /^#{1,6}\s/.test(line) || Boolean(listed) || FENCE.test(line) || MATH_BLOCK.test(line) || imageOf(line) !== null || line.trimStart().startsWith(">")
    || (line.trimStart().startsWith("|") && i + 1 < lines.length && TABLE_RULE.test(lines[i + 1].trim()));
}

function cells(row: string): Inline[][] {
  const trimmed = row.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split(/(?<!\\)\|/).map((cell) => parseInline(cell.trim().replace(/\\\|/g, "|")));
}

/** Inline formatting. Anything unmatched is kept as text, never dropped. */
export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  let plain = "";
  const flush = () => {
    if (plain) out.push({ kind: "text", text: plain });
    plain = "";
  };
  let i = 0;
  while (i < text.length) {
    const rest = text.slice(i);
    if (rest.startsWith("`")) {
      const close = text.indexOf("`", i + 1);
      if (close > i) {
        flush();
        out.push({ kind: "code", text: text.slice(i + 1, close) });
        i = close + 1;
        continue;
      }
    }
    const tex = rest.startsWith("\\(") ? /^\\\(([\s\S]*?)\\\)/.exec(rest) : rest.startsWith("$$") ? /^\$\$([^$]+)\$\$/.exec(rest) : rest.startsWith("$") ? MATH.exec(rest) : null;
    if (tex && (!rest.startsWith("$") || rest.startsWith("$$") || /[\\^_={}<>+*]|^[A-Za-z]['′]?$|^[A-Za-z]\(/.test(tex[1]))) {
      flush();
      out.push({ kind: "math", tex: tex[1].trim() });
      i += tex[0].length;
      continue;
    }
    if (rest.startsWith("\\") && /^\\[\\`*_~[\]()#|>.!-]/.test(rest)) {
      plain += text[i + 1];
      i += 2;
      continue;
    }
    const bare = /^https?:\/\/[^\s<>()]*[^\s<>().,;:!?'"*_]/.exec(rest);
    if (bare) {
      flush();
      out.push({ kind: "link", href: bare[0], children: [{ kind: "text", text: bare[0] }] });
      i += bare[0].length;
      continue;
    }
    // Among words there is no room for a picture: what it shows is said instead.
    const image = rest.startsWith("![") ? IMAGE.exec(rest) : null;
    if (image && ADDRESS.test(image[2])) {
      plain += image[1].trim() || "image";
      i += image[0].length;
      continue;
    }
    if (rest.startsWith("[")) {
      const link = /^\[([^\]]*)\]\(([^)\s]*)\)/.exec(rest);
      // `grid[blocks](a)` is a program: what is in the brackets must read as an address.
      if (link && ADDRESS.test(link[2])) {
        flush();
        out.push({ kind: "link", href: link[2], children: parseInline(link[1]) });
        i += link[0].length;
        continue;
      }
    }
    if (rest.startsWith("~~")) {
      const close = text.indexOf("~~", i + 2);
      if (close > i + 2) {
        flush();
        out.push({ kind: "strike", children: parseInline(text.slice(i + 2, close)) });
        i = close + 2;
        continue;
      }
    }
    if (rest.startsWith("**") && !rest.startsWith("***")) {
      const close = text.indexOf("**", i + 2);
      if (close > i + 2 && !isPower(text, i, close)) {
        flush();
        out.push({ kind: "strong", children: parseInline(text.slice(i + 2, close)) });
        i = close + 2;
        continue;
      }
    }
    if (rest.startsWith("***")) {
      const close = text.indexOf("***", i + 3);
      if (close > i + 3) {
        flush();
        out.push({ kind: "strong", children: [{ kind: "em", children: parseInline(text.slice(i + 3, close)) }] });
        i = close + 3;
        continue;
      }
    }
    // `_so_`, but never inside a name such as `a_b_c`.
    const under = /\w/.test(text[i - 1] || " ") ? null : /^_([^_\s](?:[^_]*[^_\s])?)_(?!\w)/.exec(rest);
    if (under) {
      flush();
      out.push({ kind: "em", children: parseInline(under[1]) });
      i += under[0].length;
      continue;
    }
    // Opens before a word and not inside one: `2*3`, `COUNT(*)` and `int *p` are not emphasis.
    if (/^\*(?:[^\s*),.;:]|\*\*[^\s*])/.test(rest) && !/\w/.test(text[i - 1] || " ")) {
      const close = closeEmphasis(text, i + 1);
      if (close > i + 1) {
        flush();
        out.push({ kind: "em", children: parseInline(text.slice(i + 1, close)) });
        i = close + 1;
        continue;
      }
    }
    plain += text[i];
    i += 1;
  }
  flush();
  return out;
}

/** Where a link may lead: the web, mail, a section, or a path. */
const ADDRESS = /^(?:[a-z][a-z0-9+.-]*:|#|\/|\.{1,2}\/|~\/|[\w.-]+\/|[\w-]+(?:\.\w+)+(?:[#:]|$))/i;

/** `x**2 + y**2`: the stars between two words with a space in between are powers. */
function isPower(text: string, open: number, close: number): boolean {
  return /\s/.test(text[open + 2]) || /\s/.test(text[close - 1]) || (/[\w)]/.test(text[open - 1] || " ") && /[\w(]/.test(text[open + 2]) && /\s/.test(text.slice(open, close)));
}

/** The single `*` closing an emphasis opened before `from`, stepping over any
 * `**strong**` inside it - "*She **works** here.*" is one emphasis. */
function closeEmphasis(text: string, from: number): number {
  let j = from;
  while (j < text.length) {
    if (text.startsWith("**", j)) {
      const close = text.indexOf("**", j + 2);
      if (close < 0) return -1;
      j = close + 2;
      continue;
    }
    if (text[j] === "*" && /[^\s(]/.test(text[j - 1]) && !/\w/.test(text[j + 1] || " ")) return j;
    j += 1;
  }
  return -1;
}

/** The plain text of inline content - for accessibility labels and tests. */
export function plainText(content: Inline[]): string {
  return content
    .map((node) => ("text" in node ? node.text : node.kind === "math" ? toText(parseTex(node.tex)) : plainText(node.children)))
    .join("");
}

/** A `code` span drawn as a formula: the text to typeset, or null where it stays code. In a maths
 * course's text (`maths`) nearly every span is one (`a_n -> 0`, `p <= 1`); elsewhere only a span
 * that is plainly a formula (`isFormulaCode`). */
export function codeFormula(span: string, maths = false): string | null {
  if (maths) return isMathsCode(span) ? mathsSource(span) : null;
  return isFormulaCode(span) ? span : null;
}

function spokenCode(span: string, maths: boolean): string {
  const formula = codeFormula(span, maths);
  return formula === null ? span : spokenTypeset(formula);
}

/** What a screen reader says of a sentence with the courses' formulas, where one is drawn in two
 * dimensions inside it (an inline view, which the sentence's own text would skip): the words and
 * each formula in its place. Null where nothing is drawn so, and the text speaks for itself. */
export function spokenText(content: Inline[], maths = false): string | null {
  const drawn = (nodes: Inline[]): boolean =>
    nodes.some((node) => {
      if (node.kind === "text") return typesetParts(node.text).some((part) => typeof part !== "string");
      if (node.kind === "code") {
        const formula = codeFormula(node.text, maths);
        return formula !== null && typesetParts(formula).some((part) => typeof part !== "string");
      }
      return "children" in node && drawn(node.children);
    });
  if (!drawn(content)) return null;
  const said = (nodes: Inline[]): string =>
    nodes
      .map((node) =>
        node.kind === "text" ? spokenTypeset(node.text)
        : node.kind === "code" ? spokenCode(node.text, maths)
        : node.kind === "math" ? toText(parseTex(node.tex))
        : said(node.children),
      )
      .join("");
  return said(content);
}

/** The address a link may open: the web or mail. A path on the server leads nowhere from here. */
export function webLink(href: string): string | null {
  return /^(https?:\/\/|mailto:)/i.test(href) ? href : null;
}
