import { folded } from "../fold";

const lines = (n: number) => Array.from({ length: n }, (_, i) => `line ${i + 1}`).join("\n");

it("a message a little long is shown whole: a button that hides few lines is worse", () => {
  expect(folded("short")).toBeNull();
  expect(folded(lines(18))).toBeNull();
  expect(folded(lines(19))).toBe(lines(12));
});

it("a line counts as the lines it takes, and one of code as one", () => {
  const wide = "word ".repeat(40).trim();
  expect(folded([wide, wide, wide, wide].join("\n"))).toBe([wide, wide].join("\n"));
  expect(folded(["```sql", wide, wide, wide, wide, "```"].join("\n"))).toBeNull();
});

it("one huge line is cut at a word, and says that it goes on", () => {
  const start = folded("word ".repeat(400))!;
  expect(start).toMatch(/word…$/);
  expect(start.length).toBeLessThan(482);
});
