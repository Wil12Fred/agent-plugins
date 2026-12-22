/* A formula drawn as a book prints it: fractions stacked, roots covered, scripts small, matrices
 * in their brackets. Everything in a row is centred on it, so a fraction's bar and the signs
 * beside it meet without measuring text. A screen reader hears the formula as it was written. */

import { useMemo } from "react";
import { Platform, StyleSheet, Text, View } from "react-native";

import { formulaChunks, isProseWord, parsePlain, parseTex, toText, typesetParts, type MathNode } from "./math";
import { SERIF, useChatStyles, type ChatColors } from "./theme";

export type FormulaProps = {
  source?: string;
  /** The formula already read, in place of `source`. */
  node?: MathNode;
  tex?: boolean;
  size?: number;
  center?: boolean;
  /** Inside a sentence: on one line, a sum's limits beside it and not above and below. */
  inline?: boolean;
};

export function Formula({ source = "", node: given, tex = false, size = 18, center = false, inline = false }: FormulaProps) {
  const styles = useChatStyles(makeStyles);
  const node = useMemo(() => given ?? (tex ? parseTex(source) : parsePlain(source)), [given, source, tex]);
  const label = source || toText(node);
  if (inline) {
    // Its baseline on the sentence's. On a phone a view in a line of text stands on the baseline,
    // so it is lowered by the part of it below its base letter's baseline (`inlineBox`); a browser
    // centres it on the line already (measured on the web build: off by the same amount).
    const depth = Platform.OS === "web" ? 0 : inlineBox(node, size).depth;
    return (
      <View style={[styles.row, depth ? { transform: [{ translateY: depth }] } : null]} accessible accessibilityRole="text" accessibilityLabel={label}>
        <Node node={node} size={size} inline />
      </View>
    );
  }
  return (
    <View style={[styles.line, center && styles.center]} accessible accessibilityRole="text" accessibilityLabel={label}>
      {/* The top row alone may break into lines, and only where a space is: each chunk stays whole. */}
      {formulaChunks(node).map((chunk, i) => (
        <View key={i} style={styles.row}>
          {chunk.map((piece, j) => (
            <Node key={j} node={piece} size={size} />
          ))}
        </View>
      ))}
    </View>
  );
}

const BIG = /^[∑∏∫∬∮]$/;
const LIMITS = /^([∑∏]|lim|max|min|argmax|argmin|sup|inf)$/;

function Node({ node, size, inline = false }: { node: MathNode; size: number; inline?: boolean }) {
  const styles = useChatStyles(makeStyles);
  const line = Math.round(size * 1.4);
  const word = (value: string, big = false) => {
    if (!value) return null;
    if (value === " ") return <View style={{ width: size * 0.28 }} />;
    // A variable leans, as in print; names, numbers and signs stand; the words of a sentence are
    // written as the sentence around the formula is.
    const variable = /^[A-Za-zα-ω][\u0300-\u036f′]*$/.test(value);
    const prose = isProseWord(value);
    const at = big ? size * (inline ? 1.2 : 1.5) : size;
    return <Text style={[prose ? styles.prose : styles.text, variable && styles.variable, { fontSize: at, lineHeight: Math.round(at * 1.4) }]}>{value}</Text>;
  };
  switch (node.kind) {
    case "text":
      return word(node.text, BIG.test(node.text));
    case "row":
      return (
        <View style={styles.row}>
          {node.items.map((item, i) => (
            <Node key={i} node={item} size={size} inline={inline} />
          ))}
        </View>
      );
    case "group": {
      const tall = isTall(node.of);
      return (
        <View style={styles.row}>
          <Fence mark={node.open} tall={tall} size={size} />
          <Node node={node.of} size={size} inline={inline} />
          <Fence mark={node.close} tall={tall} size={size} />
        </View>
      );
    }
    case "fraction": {
      const inner = Math.max(11, size * 0.86);
      return (
        <View style={styles.fraction}>
          <View style={styles.part}>
            <Node node={node.over} size={inner} inline={inline} />
          </View>
          <View style={styles.bar} />
          <View style={styles.part}>
            <Node node={node.under} size={inner} inline={inline} />
          </View>
        </View>
      );
    }
    case "root":
      return (
        <View style={styles.row}>
          <Text style={[styles.text, { fontSize: isTall(node.of) ? size * 1.7 : size * 1.1, lineHeight: isTall(node.of) ? size * 2.2 : line }]}>√</Text>
          <View style={styles.covered}>
            <Node node={node.of} size={size} inline={inline} />
          </View>
        </View>
      );
    case "matrix":
      return (
        <View style={styles.matrix}>
          <Bracket mark={node.open} side="left" />
          <View style={styles.columns}>
            {(node.rows[0] ?? []).map((_, c) => (
              <View key={c} style={node.open === "{" || node.open === "" ? styles.leftColumn : styles.column}>
                {node.rows.map((cells, r) => (
                  <View key={r} style={[styles.cell, { minHeight: line }]}>{cells[c] ? <Node node={cells[c]} size={size * 0.94} inline={inline} /> : null}</View>
                ))}
              </View>
            ))}
          </View>
          <Bracket mark={node.close} side="right" />
        </View>
      );
    case "script": {
      const small = Math.max(10, size * 0.68);
      const base = toText(node.base);
      if (LIMITS.test(base) && !inline) {
        return (
          <View style={styles.limits}>
            {node.sup ? <Node node={node.sup} size={small} /> : node.sub && BIG.test(base) ? <View style={{ height: Math.round(small * 1.4) }} /> : null}
            <Node node={node.base} size={size} />
            {node.sub ? <Node node={node.sub} size={small} /> : null}
          </View>
        );
      }
      // Two halves of one height, also when one is empty: the base stays on the line's centre.
      const half = { minHeight: Math.round(small * 1.1), justifyContent: "center" as const };
      return (
        <View style={styles.row}>
          <Node node={node.base} size={size} inline={inline} />
          <View style={styles.scripts}>
            <View style={half}>{node.sup ? <Node node={node.sup} size={small} inline={inline} /> : null}</View>
            <View style={half}>{node.sub ? <Node node={node.sub} size={small} inline={inline} /> : null}</View>
          </View>
        </View>
      );
    }
  }
}

/** How tall a formula drawn inside a sentence is, and how far below the baseline it reaches once
 * its base letter stands on the sentence's baseline: as `Node` lays it out, every row centred.
 * A letter of `size` in a line of 1.4 × `size` has its baseline 0.3 × `size` below the middle. */
export function inlineBox(node: MathNode, size: number): { height: number; depth: number } {
  const height = heightOf(node, size, true);
  return { height, depth: Math.max(0, Math.round(height / 2 - size * 0.3)) };
}

/** The line height a sentence needs to hold its inline formulas without one reaching into the
 * line above or below: as tall as the tallest, and never less than `lineHeight`. */
export function lineHeightFor(nodes: MathNode[], size: number, lineHeight: number): number {
  const tallest = nodes.reduce((most, node) => Math.max(most, inlineBox(node, size).height), 0);
  return Math.max(lineHeight, tallest ? Math.ceil(tallest) + 2 : 0);
}

/** The line height a sentence of the courses needs for what `Typeset` draws in it. */
export function typesetLineHeight(text: string, size: number, lineHeight: number): number {
  return lineHeightFor(typesetParts(text).filter((part): part is MathNode => typeof part !== "string"), size, lineHeight);
}

function heightOf(node: MathNode, size: number, inline: boolean): number {
  const line = Math.round(size * 1.4);
  switch (node.kind) {
    case "text":
      if (!node.text || node.text === " ") return 0;
      return BIG.test(node.text) ? Math.round(size * (inline ? 1.2 : 1.5) * 1.4) : line;
    case "row":
      return node.items.reduce((most, item) => Math.max(most, heightOf(item, size, inline)), 0);
    case "group": {
      const at = isTall(node.of) ? size * 1.9 : size;
      return Math.max(Math.round(at * 1.35), heightOf(node.of, size, inline));
    }
    case "fraction": {
      const inner = Math.max(11, size * 0.86);
      return heightOf(node.over, inner, inline) + heightOf(node.under, inner, inline) + 3.2;
    }
    case "root":
      return Math.max(isTall(node.of) ? size * 2.2 : line, heightOf(node.of, size, inline) + 1.2);
    case "matrix":
      return node.rows.reduce((sum, cells) => sum + Math.max(line, ...cells.map((cell) => heightOf(cell, size * 0.94, inline))), 0) + 4;
    case "script": {
      const small = Math.max(10, size * 0.68);
      const base = heightOf(node.base, size, inline);
      if (LIMITS.test(toText(node.base)) && !inline) {
        const over = node.sup ? heightOf(node.sup, small, inline) : node.sub && BIG.test(toText(node.base)) ? Math.round(small * 1.4) : 0;
        return over + base + (node.sub ? heightOf(node.sub, small, inline) : 0);
      }
      const half = Math.round(small * 1.1);
      const up = Math.max(half, node.sup ? heightOf(node.sup, small, inline) : 0);
      const down = Math.max(half, node.sub ? heightOf(node.sub, small, inline) : 0);
      return Math.max(base, up + down);
    }
  }
}

function isTall(node: MathNode): boolean {
  switch (node.kind) {
    case "fraction":
      return true;
    case "matrix":
      return node.rows.length > 1;
    case "row":
      return node.items.some(isTall);
    case "group":
    case "root":
      return isTall(node.of);
    case "script":
      return isTall(node.base);
    default:
      return false;
  }
}

function Fence({ mark, tall, size }: { mark: string; tall: boolean; size: number }) {
  const styles = useChatStyles(makeStyles);
  const at = tall ? size * 1.9 : size;
  return <Text style={[styles.text, tall && styles.thin, { fontSize: at, lineHeight: Math.round(at * 1.35) }]}>{mark}</Text>;
}

/** A bracket as tall as its matrix: drawn, since no letter is. */
function Bracket({ mark, side }: { mark: string; side: "left" | "right" }) {
  const styles = useChatStyles(makeStyles);
  if (!mark) return null;
  const left = side === "left";
  const round = mark === "(" || mark === ")" || mark === "{" || mark === "}";
  const bar = mark === "|" || mark === "‖";
  return (
    <View
      style={[
        styles.bracket,
        left ? styles.bracketLeft : styles.bracketRight,
        !bar && styles.bracketEnds,
        round && (left ? styles.roundLeft : styles.roundRight),
        mark === "‖" && (left ? styles.doubleLeft : styles.doubleRight),
      ]}
    />
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    line: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
    center: { justifyContent: "center" },
    row: { flexDirection: "row", alignItems: "center" },
    text: { color: c.text, fontFamily: SERIF },
    variable: { fontStyle: "italic" },
    /** The app's own letters, upright. */
    prose: { color: c.text },
    thin: { fontWeight: "300" },
    fraction: { alignItems: "center", marginHorizontal: 3 },
    part: { paddingHorizontal: 3 },
    bar: { height: 1.2, alignSelf: "stretch", backgroundColor: c.text, marginVertical: 1 },
    covered: { borderTopWidth: 1.2, borderTopColor: c.text, paddingHorizontal: 2, marginLeft: -1 },
    scripts: { justifyContent: "center", marginLeft: 1 },
    limits: { alignItems: "center", marginHorizontal: 3 },
    matrix: { flexDirection: "row", alignItems: "center", marginHorizontal: 3 },
    columns: { flexDirection: "row", gap: 12, paddingHorizontal: 6, paddingVertical: 2 },
    column: { alignItems: "center" },
    leftColumn: { alignItems: "flex-start" },
    cell: { justifyContent: "center" },
    bracket: { width: 6, alignSelf: "stretch", borderColor: c.text },
    bracketLeft: { borderLeftWidth: 1.4 },
    bracketRight: { borderRightWidth: 1.4 },
    bracketEnds: { borderTopWidth: 1.4, borderBottomWidth: 1.4 },
    roundLeft: { borderTopWidth: 0, borderBottomWidth: 0, borderTopLeftRadius: 10, borderBottomLeftRadius: 10 },
    roundRight: { borderTopWidth: 0, borderBottomWidth: 0, borderTopRightRadius: 10, borderBottomRightRadius: 10 },
    doubleLeft: { borderRightWidth: 1.4, width: 4 },
    doubleRight: { borderLeftWidth: 1.4, width: 4 },
  });
