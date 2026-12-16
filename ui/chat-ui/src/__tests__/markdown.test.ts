import { parseBlocks, parseInline, plainText, webLink, type Block } from "../markdown";

const kinds = (text: string) => parseBlocks(text).map((b) => b.kind);
const list = (text: string) => parseBlocks(text)[0] as Extract<Block, { kind: "list" }>;

describe("markdown as an agent writes it", () => {
  it("tells the blocks of an answer apart", () => {
    const text = "## Done\nIt works.\n\n- one\n- two\n\n```bash\nmake check\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n> note\n\n---";
    expect(kinds(text)).toEqual(["heading", "paragraph", "list", "code", "table", "quote", "rule"]);
  });

  it("keeps line breaks, and a list's own numbers when text parts it", () => {
    expect(plainText((parseBlocks("a\nb")[0] as Extract<Block, { kind: "paragraph" }>).content)).toBe("a\nb");
    const parts = parseBlocks("1. one\n\n```\nx\n```\n\n2. two");
    expect(parts.map((b) => (b.kind === "list" ? b.items[0].mark : b.kind))).toEqual(["1.", "code", "2."]);
  });

  it("reads code inside a list without its indent, and a fence still open as code", () => {
    expect(parseBlocks("- run:\n  ```sh\n  ls\n    -a\n  ```")[1]).toEqual({ kind: "code", language: "sh", text: "ls\n  -a" });
    expect(parseBlocks("```py\nprint(1)")).toEqual([{ kind: "code", language: "py", text: "print(1)" }]);
  });

  it("marks tasks done and not", () => {
    expect(list("- [x] a\n- [ ] b\n  - c").items.map((i) => [i.mark, i.depth])).toEqual([["☑", 0], ["☐", 0], ["•", 1]]);
  });

  it("ends on anything: a `|` that opens no table is a paragraph", () => {
    expect(kinds("| not a table")).toEqual(["paragraph"]);
    expect(kinds("text\n| still text\n#nospace\n*")).toEqual(["paragraph"]);
  });

  it("leaves names, products and stray marks as they are written", () => {
    for (const text of ["a_b_c and __init__.py", "2 * 3 * 4", "**open", "`open", "~/x/*.ts"]) {
      expect(plainText(parseInline(text))).toBe(text);
      expect(parseInline(text).every((n) => n.kind === "text")).toBe(true);
    }
    expect(parseInline("_so_")[0].kind).toBe("em");
    expect(parseInline("***both***")[0].kind).toBe("strong");
  });

  it("opens the web and nothing else", () => {
    expect(webLink("https://x.dev/a")).toBe("https://x.dev/a");
    for (const href of ["/home/u/a.py", "javascript:alert(1)", "file:///etc/passwd", "intent://x"]) expect(webLink(href)).toBeNull();
    const [, link, dot] = parseInline("see https://x.dev/a.");
    expect([link, dot]).toEqual([{ kind: "link", href: "https://x.dev/a", children: [{ kind: "text", text: "https://x.dev/a" }] }, { kind: "text", text: "." }]);
  });

  it("leaves the stars and brackets of a program alone, in words without code marks", () => {
    for (const text of ["x**2 + y**2", "2 ** 64 is big", "COUNT(*) and SUM(*)", "int *p, *q;", "2*3*4", "kernel[blocks, threads](args)", "f(*args, **kwargs) and g(*args)"]) {
      expect(plainText(parseInline(text))).toBe(text);
    }
    expect(parseInline("She **works** *here*").map((n) => n.kind)).toEqual(["text", "strong", "text", "em"]);
    expect(parseInline("V-**ing**, work**s**").filter((n) => n.kind === "strong")).toHaveLength(2);
  });
});

describe("markdown as a book writes it, in wrapped lines", () => {
  const book = (text: string) => parseBlocks(text, { wrapped: true });

  it("reads a program by its indent, with its empty lines, and the words around it", () => {
    const [ask, code, then] = book("What does\nit print?\n\n  def f():\n      return 1\n\n  print(f())\n\nThink first.");
    expect(ask.kind === "paragraph" && plainText(ask.content)).toBe("What does it print?");
    expect(code).toEqual({ kind: "code", language: "", text: "def f():\n    return 1\n\nprint(f())" });
    expect(then.kind).toBe("paragraph");
  });

  it("does not take a line that begins with a number for a list", () => {
    expect(book("Keys 40, 20 and\n70. Option a is the inorder.").map((b) => b.kind)).toEqual(["paragraph"]);
    expect(book("Two steps:\n1. one\n2. two").map((b) => b.kind)).toEqual(["paragraph", "list"]);
  });

  it("drops the rule a section was cut at, and keeps one between two parts", () => {
    expect(book("a\n\n---").map((b) => b.kind)).toEqual(["paragraph"]);
    expect(book("a\n\n---\n\nb").map((b) => b.kind)).toEqual(["paragraph", "rule", "paragraph"]);
  });
});
