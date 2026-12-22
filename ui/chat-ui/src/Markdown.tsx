/* A text as it was meant to look: what `markdown.ts` parses, drawn natively. Wide things (code,
 * tables) scroll sideways inside it. */

import { memo, useMemo, useState } from "react";
import { Linking, Platform, ScrollView, StyleSheet, Text, useWindowDimensions, View, type StyleProp, type TextStyle } from "react-native";

import { Formula, lineHeightFor } from "./Formula";
import { codeFormula, parseBlocks, parseInline, plainText, spokenText, webLink, type Block, type Inline } from "./markdown";
import { mathsBlock, spokenBlock, type MathsBlock, type MathsCell } from "./maths-block";
import { MediaItem } from "./Media";
import { parseTex, toText, typesetCode, typesetParts, type MathNode } from "./math";
import { MONO, useChatStyles, type ChatColors } from "./theme";

export type MarkdownProps = {
  text: string;
  /** Written in wrapped lines, as a book is: a line break is not one. */
  wrapped?: boolean;
  /** The courses' plain formulas (`x^2`, `a_n`) are raised and lowered. Not for a coding
   * agent's words, where a name must stay as it is written. */
  plainMath?: boolean;
  /** A maths course's text (with `plainMath`): its code is maths too. A code span is drawn as a
   * formula unless it is a program, and a code block with no language as its formulas, its lines
   * and columns kept. */
  maths?: boolean;
  /** Where a link leads: what to do when it is pressed, or null for words that lead nowhere.
   * Without it, links to the web open. */
  onLink?: (href: string) => (() => void) | null;
  /** The words' own look, where it is not a message's: a question's size, a note's colour. */
  textStyle?: StyleProp<TextStyle>;
};

type Draw = { textStyle?: StyleProp<TextStyle>; styles: ReturnType<typeof makeStyles>; plainMath: boolean; maths: boolean; onLink: (href: string) => (() => void) | null; size?: number; lineHeight?: number };

function openWeb(href: string): (() => void) | null {
  const target = webLink(href);
  return target ? () => void Linking.openURL(target).catch(() => {}) : null;
}

export const Markdown = memo(function Markdown({ text, wrapped = false, plainMath = false, maths = false, onLink = openWeb, textStyle }: MarkdownProps) {
  const styles = useChatStyles(makeStyles);
  const blocks = useMemo(() => parseBlocks(text, { wrapped }), [text, wrapped]);
  const look = StyleSheet.flatten([styles.body, textStyle]);
  const draw: Draw = { styles, plainMath, maths: plainMath && maths, onLink, textStyle, size: look?.fontSize, lineHeight: look?.lineHeight };
  return (
    <View style={styles.doc}>
      {blocks.map((block, i) => (
        <BlockView key={i} block={block} draw={draw} />
      ))}
    </View>
  );
});

/** One line of formatted words: strong, emphasis, code, formulas. For a place that takes a text
 * and no blocks, such as an option. */
export function InlineMarkdown({ text, plainMath = false, style }: { text: string; plainMath?: boolean; style?: StyleProp<TextStyle> }) {
  const styles = useChatStyles(makeStyles);
  const content = useMemo(() => parseInline(text), [text]);
  // A formula drawn inside the line is a view, which the line's own text would not say.
  const spoken = useMemo(() => (plainMath ? spokenText(content) : null), [content, plainMath]);
  const look = StyleSheet.flatten([styles.body, style]);
  const draw: Draw = { styles, plainMath, maths: false, onLink: openWeb, size: look?.fontSize, lineHeight: look?.lineHeight };
  return (
    <Text style={[styles.body, style, roomFor(content, draw)]} accessibilityLabel={spoken ?? undefined}>
      <Spans content={content} draw={draw} />
    </Text>
  );
}

/** The formulas a sentence draws in two dimensions, inline. */
function drawnIn(content: Inline[], draw: Draw): MathNode[] {
  if (!draw.plainMath) return [];
  return content.flatMap((node): MathNode[] => {
    if (node.kind === "text") return typesetParts(node.text).filter((part): part is MathNode => typeof part !== "string");
    if (node.kind === "code") {
      const formula = codeFormula(node.text, draw.maths);
      return formula === null ? [] : typesetParts(formula).filter((part): part is MathNode => typeof part !== "string");
    }
    return "children" in node ? drawnIn(node.children, draw) : [];
  });
}

/** A line height that holds the sentence's inline formulas (a sum with its limits, a raised power
 * of a power), so none reaches into the line above; nothing where the sentence has none. */
function roomFor(content: Inline[], draw: Draw): TextStyle | null {
  const nodes = drawnIn(content, draw);
  if (!nodes.length) return null;
  const size = draw.size ?? 16;
  const lineHeight = draw.lineHeight ?? Math.round(size * 1.45);
  const needed = lineHeightFor(nodes, size, lineHeight);
  return needed > lineHeight ? { lineHeight: needed } : null;
}

function BlockView({ block, draw }: { block: Block; draw: Draw }) {
  const { styles } = draw;
  const inline = (content: Inline[], style?: object) => (
    <Text style={[styles.body, draw.textStyle, style, roomFor(content, draw)]} selectable accessibilityLabel={(draw.plainMath && spokenText(content, draw.maths)) || undefined}>
      <Spans content={content} draw={draw} />
    </Text>
  );
  switch (block.kind) {
    case "heading":
      return (
        <Text accessibilityRole="header" selectable style={[styles.heading, block.level <= 2 ? styles.h1 : block.level === 3 ? styles.h2 : styles.h3]}>
          <Spans content={block.content} draw={draw} />
        </Text>
      );
    case "paragraph":
      return inline(block.content);
    case "quote":
      return <View style={styles.quote}>{inline(block.content, styles.quoteText)}</View>;
    case "math":
      return (
        <View style={styles.math}>
          <Formula source={block.tex} tex center />
        </View>
      );
    case "code": {
      // A maths course's block, or a block of formulas: drawn as them, laid out as written.
      const maths = draw.plainMath && !block.language ? mathsBlock(block.text, draw.maths) : null;
      if (maths) return <MathsBlockView block={maths} draw={draw} />;
      return (
        <View style={styles.code}>
          {block.language && block.language !== "text" ? <Text style={styles.language}>{block.language}</Text> : null}
          <ScrollView horizontal focusable={Platform.OS === "web"} accessibilityLabel="Code">
            <Text style={styles.pre} selectable>
              {block.text}
            </Text>
          </ScrollView>
        </View>
      );
    }
    case "image":
      return <MediaItem media={{ kind: "image", url: block.url, alt: block.alt }} />;
    case "rule":
      return <View style={styles.rule} />;
    case "list":
      return (
        <View style={styles.list}>
          {block.items.map((item, i) => (
            <View key={i} style={[styles.item, { paddingLeft: Math.min(item.depth, 4) * 16 }]}>
              <Text style={[styles.body, styles.mark]}>{item.mark}</Text>
              {inline(item.content, styles.itemText)}
            </View>
          ))}
        </View>
      );
    case "table": {
      const rows = [block.head, ...block.rows];
      const widths = block.head.map((_, c) => Math.min(220, Math.max(64, 24 + 8.5 * Math.max(...rows.map((row) => plainText(row[c] || []).length)))));
      return (
        <ScrollView horizontal focusable={Platform.OS === "web"} accessibilityLabel={`Table: ${block.head.map(plainText).join(", ")}`}>
          <View style={styles.table}>
            {rows.map((row, r) => (
              <View key={r} style={[styles.tr, r === 0 && styles.th]}>
                {widths.map((width, c) => (
                  <View key={c} style={[styles.td, { width }, c === 0 && { borderLeftWidth: 0 }]}>
                    {inline(row[c] || [], r === 0 ? styles.strong : undefined)}
                  </View>
                ))}
              </View>
            ))}
          </View>
        </ScrollView>
      );
    }
  }
}

function Spans({ content, draw }: { content: Inline[]; draw: Draw }) {
  const { styles, plainMath } = draw;
  return (
    <>
      {content.map((node, i) => {
        switch (node.kind) {
          case "text":
            return plainMath ? <Typeset key={i} text={node.text} size={draw.size} /> : node.text;
          case "code": {
            // A formula written as code (`a_n = (2n + 1) / (n + 3) -> 2`; in a maths course nearly
            // every span) is drawn as one.
            const formula = plainMath ? codeFormula(node.text, draw.maths) : null;
            if (formula !== null) return <Typeset key={i} text={formula} size={draw.size} />;
            return (
              <Text key={i} style={styles.inlineCode}>
                {plainMath ? typesetCode(node.text) : node.text}
              </Text>
            );
          }
          case "math":
            return (
              <Text key={i} style={styles.inlineMath}>
                {toText(parseTex(node.tex))}
              </Text>
            );
          case "link": {
            const open = draw.onLink(node.href);
            return (
              <Text key={i} style={open ? styles.link : undefined} accessibilityRole={open ? "link" : undefined} onPress={open ?? undefined}>
                <Spans content={node.children} draw={draw} />
              </Text>
            );
          }
          default:
            return (
              <Text key={i} style={styles[node.kind]}>
                <Spans content={node.children} draw={draw} />
              </Text>
            );
        }
      })}
    </>
  );
}

/** A line of a maths block: its formulas typeset, with room for those drawn in two dimensions. */
function MathsLine({ text, draw, style }: { text: string; draw: Draw; style?: StyleProp<TextStyle> }) {
  const size = draw.size ?? 16;
  const nodes = useMemo(() => typesetParts(text).filter((part): part is MathNode => typeof part !== "string"), [text]);
  const lineHeight = draw.lineHeight ?? Math.round(size * 1.45);
  return (
    <Text style={[draw.styles.body, draw.textStyle, style, nodes.length ? { lineHeight: lineHeightFor(nodes, size, lineHeight) } : null]} selectable>
      <Typeset text={text} size={size} />
    </Text>
  );
}

/** A maths course's code block as its formulas: lines as lines, columns as a table that wraps its
 * widest column instead of cutting any off, a bracketed matrix monospaced and lined up. Read out
 * whole, line by line (`spokenBlock`). */
function MathsBlockView({ block, draw }: { block: MathsBlock; draw: Draw }) {
  const { styles } = draw;
  const label = spokenBlock(block);
  switch (block.kind) {
    case "lines":
      return (
        <View style={styles.mathsBlock} accessible accessibilityRole="text" accessibilityLabel={label}>
          {block.lines.map((line, i) =>
            line.text ? <MathsLine key={i} text={line.text} draw={draw} style={line.indent ? { paddingLeft: Math.min(line.indent, 12) * 5 } : undefined} /> : <View key={i} style={styles.mathsGap} />,
          )}
        </View>
      );
    case "table":
      return <MathsTable block={block} draw={draw} label={label} />;
    case "aligned":
      return (
        <View style={styles.code} accessible accessibilityRole="text" accessibilityLabel={label}>
          <ScrollView horizontal focusable={Platform.OS === "web"}>
            <Text style={styles.pre} selectable>
              {block.lines.join("\n")}
            </Text>
          </ScrollView>
        </View>
      );
  }
}

const COLUMN_GAP = 14;

/** Columns lined up as the source lines them up. Each column but one is as wide as its widest
 * cell (measured, so a font size of any scale fits); the one with the most in it takes the rest
 * of the line and wraps, so no column is ever cut off or pushed past the screen. */
function MathsTable({ block, draw, label }: { block: Extract<MathsBlock, { kind: "table" }>; draw: Draw; label: string }) {
  const { styles } = draw;
  const { fontScale } = useWindowDimensions();
  const [widths, setWidths] = useState<Record<string, number>>({});
  const at = (column: number) => `${fontScale}|${column}`;
  const record = (column: number, width: number) =>
    setWidths((now) => ((now[at(column)] ?? 0) >= Math.ceil(width) ? now : { ...now, [at(column)]: Math.ceil(width) }));
  const covers = (cell: MathsCell) => cell.column <= block.flexible && block.flexible < cell.column + cell.span;
  const fixed = (cell: MathsCell): number | undefined => {
    let sum = COLUMN_GAP * (cell.span - 1);
    for (let c = cell.column; c < cell.column + cell.span; c += 1) {
      const width = widths[at(c)];
      if (width === undefined) return undefined;
      sum += width;
    }
    return sum;
  };
  return (
    <View style={styles.mathsBlock} accessible accessibilityRole="text" accessibilityLabel={label}>
      {block.rows.map((row, r) => (
        <View key={r} style={styles.mathsRow}>
          {row.map((cell, i) => {
            const flexible = covers(cell) || (i === row.length - 1 && !row.some(covers));
            return (
              <View
                key={i}
                style={flexible ? styles.mathsWide : [styles.mathsCell, { minWidth: fixed(cell) }]}
                onLayout={!flexible && cell.span === 1 ? (event) => record(cell.column, event.nativeEvent.layout.width) : undefined}
              >
                <MathsLine text={cell.text} draw={draw} />
              </View>
            );
          })}
        </View>
      ))}
    </View>
  );
}

/** A sentence's formulas as printed: on its line where Unicode has the letters, and drawn where it
 * has none (`S_N`, `∑ₙ₌₀^∞`, `e^(-x^2)`). */
export function Typeset({ text, size = 16 }: { text: string; size?: number }) {
  const parts = useMemo(() => typesetParts(text), [text]);
  return (
    <>
      {parts.map((part, i) => (typeof part === "string" ? part : <Formula key={i} node={part} size={size} inline />))}
    </>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    doc: { gap: 10 },
    body: { fontSize: 16, lineHeight: 23, color: c.text },
    heading: { color: c.text, fontWeight: "700", marginTop: 4 },
    h1: { fontSize: 20 },
    h2: { fontSize: 18 },
    h3: { fontSize: 16 },
    strong: { fontWeight: "700" },
    em: { fontStyle: "italic" },
    strike: { textDecorationLine: "line-through", color: c.muted },
    inlineCode: { fontFamily: MONO, fontSize: 14, backgroundColor: c.sunken },
    inlineMath: { fontStyle: "italic" },
    math: { paddingVertical: 6 },
    link: { color: c.accent, textDecorationLine: "underline" },
    code: { backgroundColor: c.sunken, borderColor: c.border, borderWidth: 1, borderRadius: 8, padding: 10, gap: 4 },
    language: { color: c.muted, fontSize: 12 },
    pre: { fontFamily: MONO, fontSize: 13, lineHeight: 19, color: c.text },
    rule: { height: 1, backgroundColor: c.border, marginVertical: 4 },
    quote: { borderLeftWidth: 3, borderLeftColor: c.border, paddingLeft: 10 },
    quoteText: { color: c.muted },
    list: { gap: 5 },
    item: { flexDirection: "row", gap: 8 },
    mark: { minWidth: 14 },
    itemText: { flex: 1 },
    table: { borderWidth: 1, borderColor: c.border, borderRadius: 8, overflow: "hidden" },
    tr: { flexDirection: "row", borderTopWidth: 1, borderTopColor: c.border },
    th: { backgroundColor: c.sunken, borderTopWidth: 0 },
    td: { padding: 8, borderLeftWidth: 1, borderLeftColor: c.border },
    mathsBlock: { gap: 4, paddingVertical: 4, paddingLeft: 4 },
    mathsGap: { height: 8 },
    mathsRow: { flexDirection: "row", alignItems: "flex-start", columnGap: COLUMN_GAP },
    mathsCell: { flexShrink: 0, maxWidth: "45%" },
    mathsWide: { flex: 1, minWidth: 0 },
  });
