/* The shared palette (StudyTutor's STUDY-0140): every pair both apps draw clears its WCAG minimum in
 * light and dark, computed, not eyeballed; the ten ChatColors are the palette's own colours; and a
 * choice resolves to the palette it names. Each app runs the pairs again on its own palette. */

import {
  CONTRAST_PAIRS,
  DARK,
  DECORATIVE,
  DEFAULT_THEME_CHOICE,
  LIGHT,
  PALETTES,
  THEME_CHOICES,
  contrast,
  failingPairs,
  luminance,
  paletteFor,
  parseThemeChoice,
  resolveScheme,
  token,
} from "../palette";

describe("WCAG contrast", () => {
  it("computes the reference ratios WCAG publishes", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrast("#ffffff", "#ffffff")).toBeCloseTo(1, 5);
    // #767676 on white is the textbook 4.54:1.
    expect(contrast("#767676", "#ffffff")).toBeCloseTo(4.54, 2);
    expect(() => luminance("white")).toThrow();
  });

  it("would catch a pair that fails: light text on the dark ground", () => {
    expect(contrast(LIGHT.text, DARK.background)).toBeLessThan(4.5);
    expect(failingPairs({ ...LIGHT, text: DARK.text }, CONTRAST_PAIRS)).toContain(`text on background: ${contrast(DARK.text, LIGHT.background).toFixed(2)} < 4.5`);
  });

  for (const scheme of ["light", "dark"] as const) {
    it.each(CONTRAST_PAIRS.map(([fg, bg, min]) => [fg, bg, min]))(`${scheme}: %s on %s is at least %d:1`, (fg, bg, min) => {
      expect(contrast(token(PALETTES[scheme], fg as string), token(PALETTES[scheme], bg as string))).toBeGreaterThanOrEqual(min as number);
    });
  }

  it("checks every colour of the palette in at least one pair", () => {
    const used = new Set<string>(CONTRAST_PAIRS.flatMap(([fg, bg]) => [fg, bg]));
    const missing = Object.keys(LIGHT).filter((k) => k !== "scheme" && !used.has(k) && !DECORATIVE.includes(k as never));
    expect(missing).toEqual([]);
  });

  it("reads a dotted name, and says when there is no such colour", () => {
    expect(token({ ...LIGHT, states: { low: "#b42318" } }, "states.low")).toBe("#b42318");
    expect(() => token(LIGHT, "nothing")).toThrow("no colour nothing");
  });

  it("dark is a night palette: near-black, not pure black, and text below white", () => {
    expect(luminance(DARK.background)).toBeLessThan(0.01);
    expect(DARK.background).not.toBe("#000000");
    expect(luminance(DARK.text)).toBeLessThan(luminance("#ffffff"));
    expect(contrast(DARK.text, DARK.background)).toBeLessThan(17);
  });
});

describe("the palette's ChatColors", () => {
  it.each(["light", "dark"] as const)("%s: each is one of the palette's own colours, and what the person wrote is solid accent", (scheme) => {
    const p = PALETTES[scheme];
    expect([p.card, p.sunken, p.accent, p.onAccent, p.danger, p.muted]).toEqual([p.surface, p.codeBg, p.primary, p.primaryText, p.bad, p.proseMuted]);
    expect([p.mine, p.onMine]).toEqual([p.accent, p.onAccent]);
  });

  it("gives both palettes the same colours", () => {
    expect(Object.keys(DARK).sort()).toEqual(Object.keys(LIGHT).sort());
  });
});

describe("the theme choice", () => {
  it.each([
    ["system", "light", "light"],
    ["system", "dark", "dark"],
    ["system", null, "light"],
    ["system", "unspecified", "light"],
    ["light", "dark", "light"],
    ["dark", "light", "dark"],
    ["dark", null, "dark"],
    [undefined, "dark", "dark"],
    ["nonsense", "dark", "dark"],
  ])("choice %s on a %s phone paints %s", (choice, system, scheme) => {
    expect(resolveScheme(choice as never, system as never)).toBe(scheme);
    expect(paletteFor(choice as never, system as never)).toBe(scheme === "dark" ? DARK : LIGHT);
  });

  it("paints an app's own palettes when it gives them", () => {
    const own = { light: { ...LIGHT, extra: "#000000" }, dark: { ...DARK, extra: "#ffffff" } };
    expect(paletteFor("dark", "light", own)).toBe(own.dark);
  });

  it("defaults to System, and reads anything unknown as System", () => {
    expect(DEFAULT_THEME_CHOICE).toBe("system");
    expect(THEME_CHOICES).toEqual(["system", "light", "dark"]);
    for (const choice of THEME_CHOICES) expect(parseThemeChoice(choice)).toBe(choice);
    for (const raw of [null, undefined, "", "Dark", "auto", 3, {}]) expect(parseThemeChoice(raw)).toBe("system");
  });
});
