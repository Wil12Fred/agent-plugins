/* What a sentence with an inline formula computes for its look: room enough for the formula, and
 * the formula's baseline on the sentence's (the UX review: an inline ∑ with its limits reached into
 * the line above on Android; a raised e^(−x²) left the rest of its line low). */

import { act } from "react";
import { Platform, StyleSheet, Text } from "react-native";
import { createRoot, type Root, type TestInstance } from "test-renderer";

jest.mock("../Media", () => ({ MediaItem: () => null }));

import { inlineBox, lineHeightFor, typesetLineHeight } from "../Formula";
import { InlineMarkdown, Markdown, Typeset } from "../Markdown";
import { parsePlain } from "../math";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
const os = Platform.OS;
beforeEach(() => {
  root = createRoot();
});
afterEach(async () => {
  await act(async () => root.unmount());
  Object.defineProperty(Platform, "OS", { value: os, configurable: true });
});

const flat = (node: TestInstance) => StyleSheet.flatten(node.props.style) ?? {};
/** The sentence's own text: the outermost node with the body's size. */
const sentence = () => root.container.queryAll((node: TestInstance) => flat(node).fontSize === 16)[0];
const formulas = () => root.container.queryAll((node: TestInstance) => node.props.accessibilityRole === "text" && node.props.accessible === true);

describe("the metrics", () => {
  it("a sum with its limits is taller than a line of text, and reaches below the baseline", () => {
    const sum = parsePlain("∑_(n=0)^∞");
    const box = inlineBox(sum, 16);
    expect(box.height).toBeGreaterThan(23);
    expect(box.depth).toBeGreaterThan(0);
    expect(lineHeightFor([sum], 16, 23)).toBe(Math.ceil(box.height) + 2);
  });

  it("a sentence with no two-dimensional formula keeps its line height", () => {
    expect(typesetLineHeight("x^2 + a_n = 3", 16, 23)).toBe(23);
    expect(typesetLineHeight("e^(-x^2) = 1 - x^2", 16, 23)).toBeGreaterThan(23);
  });
});

describe("the computed style", () => {
  it("a paragraph holding ∑ₙ₌₀^∞ gets the line height the sum needs", async () => {
    await act(async () => root.render(<Markdown text={"The series S_N = sum_(n=0)^N x^n converges for every x and more words to wrap."} plainMath />));
    const needed = typesetLineHeight("The series S_N = sum_(n=0)^N x^n converges", 16, 23);
    expect(needed).toBeGreaterThan(23);
    const text = root.container.queryAll((node: TestInstance) => flat(node).lineHeight === needed);
    expect(text.length).toBeGreaterThan(0);
  });

  it("a paragraph without one keeps the body's 23", async () => {
    await act(async () => root.render(<InlineMarkdown text="a plain line with x^2" plainMath />));
    expect(flat(sentence()).lineHeight).toBe(23);
  });

  it("on a phone the inline formula is lowered onto the sentence's baseline", async () => {
    Object.defineProperty(Platform, "OS", { value: "android", configurable: true });
    await act(async () =>
      root.render(
        <Text style={{ fontSize: 16, lineHeight: typesetLineHeight("gives e^(-x^2) = 1", 16, 23) }}>
          gives <Typeset text="e^(-x^2)" size={16} /> = 1
        </Text>,
      ),
    );
    const [formula] = formulas();
    const { depth } = inlineBox(parsePlain("e^(-x^2)"), 16);
    expect(depth).toBeGreaterThan(0);
    expect(flat(formula).transform).toEqual([{ translateY: depth }]);
  });

  it("in a browser, which centres it already, it is not moved", async () => {
    Object.defineProperty(Platform, "OS", { value: "web", configurable: true });
    await act(async () => root.render(<Typeset text="e^(-x^2)" size={16} />));
    const [formula] = formulas();
    expect(flat(formula).transform).toBeUndefined();
  });
});
