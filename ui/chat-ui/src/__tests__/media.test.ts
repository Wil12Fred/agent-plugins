/* The pictures and recordings of an answer: what is a picture in a text, and the sums. */

import { parseBlocks, parseInline, plainText } from "../markdown";
import { clock, frameOf, grownWidth, oneAtATime, wholeSizes } from "../media-types";

test("a picture grows with the font size above 1, at most 2.5 times its place", () => {
  expect(grownWidth(330, 1)).toBeNull();
  expect(grownWidth(330, 1.03)).toBeNull();
  expect(grownWidth(0, 2)).toBeNull();
  expect(grownWidth(330, 1.3)).toBe(429);
  expect(grownWidth(330, 2)).toBe(660);
  expect(grownWidth(330, 4)).toBe(825);
});

test("enlarging never makes a grown picture smaller", () => {
  expect(wholeSizes(1)).toEqual({ open: 1, larger: 2.5 });
  expect(wholeSizes(2)).toEqual({ open: 2, larger: 3 });
  for (const scale of [1, 1.15, 1.3, 2]) {
    const { open, larger } = wholeSizes(scale);
    expect(open).toBeGreaterThanOrEqual(scale);
    expect(larger).toBeGreaterThan(open);
  }
});

test("a picture alone on its line is a picture, also right under a paragraph", () => {
  expect(parseBlocks('Look:\n![A cell](/m/cell.svg "Fig. 1")\nand on.')).toEqual([
    { kind: "paragraph", content: [{ kind: "text", text: "Look:" }] },
    { kind: "image", alt: "A cell", url: "/m/cell.svg" },
    { kind: "paragraph", content: [{ kind: "text", text: "and on." }] },
  ]);
});

test("among words it is its alt, and no link to its address is left", () => {
  expect(parseInline("see ![a cell](https://example.test/c.png) here")).toEqual([{ kind: "text", text: "see a cell here" }]);
  expect(plainText(parseInline("see ![](https://example.test/c.png)"))).toBe("see image");
});

test("what only resembles a picture stays as written: code, a half that is still arriving", () => {
  expect(parseBlocks("```\n![a](/b.png)\n```")[0].kind).toBe("code");
  expect(parseBlocks("![a cell](/m/ce")).toEqual([{ kind: "paragraph", content: [{ kind: "text", text: "![a cell](/m/ce" }] }]);
  expect(parseInline("[a](/b)")[0].kind).toBe("link");
});

test("the place of a picture is known without its size, and never too thin to press", () => {
  expect(frameOf({ width: 800, height: 400 }).aspectRatio).toBe(2);
  expect(frameOf({}).aspectRatio).toBeCloseTo(4 / 3);
  expect(frameOf({ width: 100, height: 0 }).aspectRatio).toBeCloseTo(4 / 3);
  expect(frameOf({ width: 5000, height: 10 }).aspectRatio).toBe(3);
  const tall = frameOf({ width: 100, height: 200 });
  expect(tall.maxWidth / tall.aspectRatio).toBeLessThanOrEqual(420);
});

test("a length is told in minutes and seconds, and not told when it is not known", () => {
  expect([clock(5), clock(65), clock(59.7), clock(undefined), clock(NaN)]).toEqual(["0:05", "1:05", "1:00", "", ""]);
});

test("a recording that starts stops the one before, and not itself", () => {
  const one = oneAtATime();
  const a = jest.fn();
  const b = jest.fn();
  one.start(a);
  one.start(a);
  expect(a).not.toHaveBeenCalled();
  one.start(b);
  expect(a).toHaveBeenCalledTimes(1);
  one.end(a);
  one.start(a);
  expect(b).toHaveBeenCalledTimes(1);
});

test("silence stops whoever sounds, once, and one that comes after can sound", () => {
  const one = oneAtATime();
  const a = jest.fn();
  one.stop();
  one.start(a);
  one.stop();
  one.stop();
  expect(a).toHaveBeenCalledTimes(1);
  one.start(a);
  expect(a).toHaveBeenCalledTimes(1);
});

test("passes a suspended recording's resume callback to the sound that replaced it", () => {
  const one = oneAtATime();
  const voice = Object.assign(jest.fn(), { resume: jest.fn() });
  const clip = jest.fn();
  one.start(voice);
  one.start(clip);
  one.end(clip);
  expect(voice).toHaveBeenCalledTimes(1);
  expect(voice.resume).toHaveBeenCalledTimes(1);
});

test("a carried resume is used once: a replaced sound played again later does not reopen the voice", () => {
  const one = oneAtATime();
  const voice = Object.assign(jest.fn(), { resume: jest.fn() });
  const a = jest.fn();
  const b = jest.fn();
  one.start(voice);
  one.start(a);
  one.start(b);
  one.end(b);
  expect(voice.resume).toHaveBeenCalledTimes(1);
  const fresh = jest.fn();
  one.start(fresh);
  one.start(a);
  one.end(a);
  expect(voice.resume).toHaveBeenCalledTimes(1);
  expect(a).not.toHaveProperty("resume");
});
