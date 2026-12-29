import { boxFor, hasReset, levelOf, ordered, shownFor, span, type PlanLimit } from "../limits";

const NOW = 1_798_185_000;
const at = (window: string, percent: number | null, engine = "claude", extra: Partial<PlanLimit> = {}): PlanLimit => ({
  sensor: `${engine}.${window}`,
  engine,
  window,
  percent,
  resets_at: NOW + 3600,
  at: NOW - 60,
  state: percent === null ? "reset" : "ok",
  ...extra,
});

describe("the plan's limit in a chat's bar", () => {
  it("is the week of the chat's engine, said as used, with its level", () => {
    const shown = shownFor([at("5h", 20), at("week", 45), at("week", 99, "codex")], "claude", NOW);
    expect(shown).toMatchObject({ text: "45% wk", level: "normal", stale: false });
    expect(shown?.label).toBe("Claude weekly limit: 45 percent used, normal. Resets in 1 h. As of 1 min ago. Double-tap for details.");
  });

  it("is the 5 hours once those are nearly gone: they stop a task", () => {
    expect(shownFor([at("5h", 92), at("week", 45)], "claude", NOW)).toMatchObject({ text: "92% 5h", level: "critical" });
    // Control: under the mark, the week stays.
    expect(shownFor([at("5h", 89), at("week", 45)], "claude", NOW)?.text).toBe("45% wk");
  });

  it("never shows the percent of a window that has reset since it was read", () => {
    // Measured: Codex's 5 hours read at 1 % had reset hours before; and a reading may pass its reset while on screen.
    expect(shownFor([at("week", 80, "claude", { resets_at: NOW - 1 })], "claude", NOW)).toMatchObject({ text: "— wk", level: "unknown" });
    expect(hasReset(at("5h", null), NOW)).toBe(true);
    expect(hasReset(at("5h", 3), NOW)).toBe(false);
  });

  it("says a reading is old, and keeps its level: use only grows until the reset", () => {
    const old = shownFor([at("week", 75, "claude", { at: NOW - 7 * 3600 })], "claude", NOW);
    expect(old).toMatchObject({ level: "warning", stale: true });
    expect(old?.label).toContain("stale");
    expect(shownFor([at("week", 75, "claude", { at: NOW - 5 * 3600 })], "claude", NOW)?.stale).toBe(false);
    expect(shownFor([at("5h", 10, "claude", { at: NOW - 31 * 60 })], "claude", NOW)?.stale).toBe(true);
  });

  it("is nothing for an engine never read: not a 0", () => {
    expect(shownFor([at("week", 45)], "codex", NOW)).toBeNull();
  });

  it("has three levels, by the use", () => {
    expect([levelOf(69), levelOf(70), levelOf(89), levelOf(90)]).toEqual(["normal", "warning", "warning", "critical"]);
  });
});

describe("a Codex chat's bar: the week, then the 5 hours", () => {
  it("shows both, in that order, each with its own level, and the icon takes the worst", () => {
    const shown = shownFor([at("5h", 92, "codex"), at("week", 45, "codex"), at("week", 10)], "codex", NOW);
    expect(shown?.text).toBe("45% wk · 92% 5h");
    expect(shown?.parts.map((one) => one.level)).toEqual(["normal", "critical"]);
    expect(shown?.level).toBe("critical");
    expect(shown?.label).toBe("ChatGPT limits: weekly 45 percent used, normal, resets in 1 h; 5-hour 92 percent used, critical, resets in 1 h. Double-tap for details.");
  });

  it("is a dash with its unit for a window that reset, never a 0, and keeps the other", () => {
    // Measured: Codex's 5 hours came reset while its week was at 8 %.
    const shown = shownFor([at("week", 8, "codex"), at("5h", null, "codex")], "codex", NOW);
    expect(shown?.text).toBe("8% wk · — 5h");
    expect(shown?.level).toBe("normal");
    expect(shown?.label).toContain("5-hour reset, waiting for a new reading");
    expect(shownFor([at("5h", null, "codex")], "codex", NOW)?.text).toBe("— 5h");
    expect(shownFor([at("week", 75, "codex")], "codex", NOW)?.text).toBe("75% wk");
  });

  it("dims a window only old, not the other", () => {
    const shown = shownFor([at("week", 45, "codex"), at("5h", 10, "codex", { at: NOW - 31 * 60 })], "codex", NOW);
    expect(shown?.parts.map((one) => one.stale)).toEqual([false, true]);
    expect(shown?.stale).toBe(false);
  });

  it("is one window still in a Claude chat: Claude Code gives only its week", () => {
    // Control: the same readings for Claude stay as they were.
    expect(shownFor([at("5h", 20), at("week", 45)], "claude", NOW)?.parts.map((one) => one.text)).toEqual(["45% wk"]);
  });
});

describe("the panel", () => {
  it("lists the chat's engine first, the week before the 5 hours", () => {
    const rows = ordered([at("5h", 1, "codex"), at("5h", 2), at("week", 3, "codex"), at("week", 4)], "codex");
    expect(rows.map((one) => one.sensor)).toEqual(["codex.week", "codex.5h", "claude.week", "claude.5h"]);
  });

  it("says a time to the minute", () => {
    expect([span(59), span(300), span(7800), span(3600), span(187200), span(172800)]).toEqual(["1 min", "5 min", "2 h 10 min", "1 h", "2 d 4 h", "2 d"]);
  });
});

describe("an engine's box in the list", () => {
  it("is the most used window read, as a bare percent, in that window's level", () => {
    // Codex: the 5 hours bind more than the week, so the box says them; Claude: its week.
    expect(boxFor([at("week", 8, "codex"), at("5h", 92, "codex")], "codex", NOW)).toMatchObject({ figure: "92%", level: "critical" });
    expect(boxFor([at("week", 45, "codex"), at("5h", 10, "codex")], "codex", NOW)).toMatchObject({ figure: "45%", level: "normal" });
    expect(boxFor([at("week", 45), at("5h", 20)], "claude", NOW)).toMatchObject({ figure: "45%", level: "normal" });
  });

  it("leaves out a window that reset, is a dash when all did, and is nothing when none was read", () => {
    // Control for the dash: the reset 5 hours are not a 0 that would hide the week.
    expect(boxFor([at("week", 8, "codex"), at("5h", null, "codex")], "codex", NOW)?.figure).toBe("8%");
    expect(boxFor([at("week", null, "codex"), at("5h", null, "codex")], "codex", NOW)).toMatchObject({ figure: "—", level: "unknown" });
    expect(boxFor([at("week", 45)], "codex", NOW)).toBeNull();
  });
});
