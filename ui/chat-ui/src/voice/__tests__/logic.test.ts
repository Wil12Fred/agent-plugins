/* Voice mode's rules. */

import { announcedFor, detect, mustCheck, newDetector, sentencesOf, stateLine, VAD, VOICE_ENGLISH, type Detected, type Detector, type VoiceTexts } from "../logic";

const END_SILENCE_MS = { roleplay: 1800, tutor: 1200 };
const readingLine = VOICE_ENGLISH.reading;
const T: VoiceTexts = VOICE_ENGLISH;

/** Feeds `levels` (one per tick, 100 ms apart) and answers what happened, with its time. */
function run(levels: number[], endMs: number, barge = false, start: Detector = newDetector(0)): { heard: [Detected, number][]; state: Detector } {
  let state = start;
  const heard: [Detected, number][] = [];
  // As the loop does: it stops listening once a turn ends or it pauses.
  for (let index = 0; index < levels.length; index += 1) {
    const now = (index + 1) * VAD.tickMs;
    const [next, what] = detect(state, levels[index], now, endMs, barge);
    state = next;
    if (what !== "none") heard.push([what, now]);
    if (what === "end" || what === "cap" || what === "idle") break;
  }
  return { heard, state };
}

const quiet = (ticks: number) => Array(ticks).fill(-70);
const loud = (ticks: number, db = -30) => Array(ticks).fill(db);

describe("the detector", () => {
  it("starts after 150 ms over the floor and ends after the place's silence", () => {
    const { heard } = run([...quiet(3), ...loud(10), ...quiet(25)], END_SILENCE_MS.roleplay);
    expect(heard.map(([what]) => what)).toEqual(["speech", "end"]);
    const [[, began], [, ended]] = heard;
    expect(began).toBe(600); // loud from 400 ms; 150 ms later at the next tick
    expect(ended - 1400).toBeGreaterThanOrEqual(1800); // quiet from 1400 ms
  });

  it("waits 1.8 s in the role-play and 1.2 s in the chat", () => {
    const levels = [...quiet(3), ...loud(5), ...quiet(15), ...loud(5), ...quiet(30)];
    expect(run(levels, END_SILENCE_MS.tutor).heard.filter(([what]) => what === "end").length).toBe(1);
    // A 1.5 s pause mid-sentence does not end a role-play turn.
    const roleplay = run(levels, END_SILENCE_MS.roleplay).heard;
    expect(roleplay.map(([what]) => what)).toEqual(["speech", "end"]);
    expect(roleplay[1][1]).toBeGreaterThan(2800 + 1800 - 1);
  });

  it("a short noise is not speech, and silence puts it on hold after 2 minutes", () => {
    expect(VAD.idleMs).toBe(120_000);
    const levels = [...quiet(3), -30, ...quiet(VAD.idleMs / VAD.tickMs)];
    expect(run(levels, 1200).heard).toEqual([["idle", VAD.idleMs]]);
  });

  it("a turn is cut at 60 s", () => {
    const { heard } = run([...quiet(3), ...loud(VAD.maxTurnMs / VAD.tickMs + 10)], 1200);
    expect(heard.map(([what]) => what)).toEqual(["speech", "cap"]);
  });

  it("over an answer read aloud it needs 20 dB for 250 ms, and never pauses", () => {
    const floor = newDetector(0, -60);
    // 15 dB over the floor would start a turn, not a barge-in.
    expect(run(loud(20, -45), 1200, true, floor).heard).toEqual([]);
    expect(run(loud(2, -35), 1200, true, floor).heard).toEqual([]);
    expect(run(loud(4, -35), 1200, true, floor).heard.map(([what]) => what)).toEqual(["speech"]);
    expect(run(quiet(400), 1200, true, floor).heard).toEqual([]);
  });

  it("a level under -50 dBFS is never speech, whatever the floor", () => {
    expect(run([...Array(3).fill(-160), ...loud(10, -55)], 1200).heard).toEqual([]);
  });
});

describe("the sentences read aloud", () => {
  it("are cut at full stops, questions and line ends, not at e.g., Mr. or a list's number", () => {
    expect(sentencesOf("Hello, Mr. Smith. Is it e.g. a cat? Yes!\n1. One item\n2. Another", true)).toEqual([
      "Hello, Mr. Smith.",
      "Is it e.g. a cat?",
      "Yes!",
      "1. One item",
      "2. Another",
    ]);
  });

  it("hold back the last piece until it ends, and never change the ones read", () => {
    const answer = "The present perfect joins a past action to now. It is formed with have.";
    const seen: string[][] = [];
    for (let end = 1; end <= answer.length; end += 1) seen.push(sentencesOf(answer.slice(0, end), false));
    expect(seen[seen.length - 1]).toEqual(["The present perfect joins a past action to now."]);
    seen.forEach((now, index) => {
      if (index) expect(now.slice(0, seen[index - 1].length)).toEqual(seen[index - 1]);
    });
    expect(sentencesOf(answer, true)).toHaveLength(2);
  });

  it("leave out code, and wait for a code block to close", () => {
    expect(sentencesOf("Look:\n```\nprint(1)\n```\nThat prints one.", true)).toEqual(["Look:", "That prints one."]);
    expect(sentencesOf("Look at this.\n```\nprint(1)", false)).toEqual(["Look at this."]);
    expect(sentencesOf("Look at this.\n```\nprint(1)", true)).toEqual(["Look at this."]);
  });
});

describe("the words", () => {
  it("fewer than two words are always checked", () => {
    expect(mustCheck("Yes")).toBe(true);
    expect(mustCheck("  ")).toBe(true);
    expect(mustCheck("Yes please")).toBe(false);
  });

  it("uses the configured short-turn floor, including zero to turn it off", () => {
    expect(mustCheck("Yes")).toBe(true);
    expect(mustCheck("Yes", 0)).toBe(false);
    expect(mustCheck("One two", 3)).toBe(true);
    expect(mustCheck("One two three", 3)).toBe(false);
  });

  it("the count has no total until the answer is all there", () => {
    expect(readingLine(2, null, false)).toBe("Reading aloud, sentence 2");
    expect(readingLine(2, 5, false)).toBe("Reading aloud, sentence 2 of 5");
    expect(readingLine(2, 5, true)).toBe("Read aloud up to sentence 2 of 5");
  });

  it("the state line says only what is true", () => {
    expect(stateLine("speaking", "Alex", T, true).words).toBe("Alex is speaking — talk or press Stop to interrupt");
    expect(stateLine("speaking", "Alex", T, false).words).toBe("Alex is speaking — press Stop to interrupt");
    expect(stateLine("paused", "Alex", T, false, "idle")).toEqual({ mark: "⏸\uFE0E", words: "On hold — nothing heard for 2 minutes" });
    expect(stateLine("paused", "Alex", T, false, "left").words).toBe("On hold — you left the screen");
    expect(stateLine("paused", "Alex", T, false, "muted").words).toBe("Muted — the microphone is off");
    expect(stateLine("speaking", "Alex", T, false, "muted", true).words).toBe("Alex is speaking — muted, so it will not listen after");
    expect(announcedFor("paused", T, "muted")).toBe("Muted");
    expect(stateLine("sending", "Alex", T, false, "muted", true).words).toBe("Alex is answering… Muted: it will not listen after.");
    expect(announcedFor("paused", T, "idle")).toBe("On hold");
    expect(stateLine("listening", "Sam", T, false).mark).toBe("●");
    // The words are the app's.
    const own = { ...T, line: { ...T.line, listening: "Escuchando", answering: (who: string) => `${who} responde…` } };
    expect(stateLine("listening", "Sam", own, false).words).toBe("Escuchando");
    expect(stateLine("sending", "Sam", own, false).words).toBe("Sam responde…");
  });
});
