/* Voice mode's loop, with a fake microphone, speaker, server and clock. */

import { VOICE_ENGLISH, type VoiceOptions } from "../logic";
import { clipEar, VoiceLoop, type Heard, type SendMeta, type VoiceApi, type VoiceState } from "../loop";

const FAILURES = VOICE_ENGLISH.failures;
const TUTOR: VoiceOptions = { endSilenceMs: 1200 };

type Rig = ReturnType<typeof rig>;

function rig({ check = false, barge = true, heard = "I would like a table for two.", fail = 0, extra = undefined as unknown, options: given = TUTOR } = {}) {
  // Every turn held for checking: what a turn too short to send gets (`holdUnderWords`).
  const options = check ? { ...given, holdUnderWords: 100 } : given;
  let failures = fail;
  let level = -70;
  const said: string[] = [];
  const played: string[] = [];
  const sent: [string, SendMeta][] = [];
  const states: VoiceState[] = [];
  let finishPlay: (() => void) | null = null;
  let answerOf: ((text: string) => void) | null = null;
  const mic = {
    starts: 0,
    drops: 0,
    start: jest.fn(async () => {
      mic.starts += 1;
    }),
    level: () => level,
    stop: jest.fn(async () => ({ uri: "file:///turn.m4a", type: "audio/mp4" })),
    drop: jest.fn(async () => {
      mic.drops += 1;
    }),
  };
  const speaker = {
    play: jest.fn(
      (source: { uri: string }) =>
        new Promise<void>((resolve) => {
          played.push(source.uri);
          finishPlay = resolve;
        }),
    ),
    stop: jest.fn(() => {
      finishPlay?.();
      finishPlay = null;
    }),
  };
  const hear = jest.fn(async (): Promise<Heard> => (extra === undefined ? { text: heard } : { text: heard, extra }));
  const api: VoiceApi = {
    hear,
    parts: jest.fn(async (sentence: string) => [`id:${sentence}`]),
    source: (id: string) => ({ uri: id }),
    warm: jest.fn(),
  };
  const turn = { start: jest.fn(), end: jest.fn() };
  const loop = new VoiceLoop({
    ear: clipEar(mic, hear),
    speaker,
    api,
    options,
    texts: VOICE_ENGLISH,
    bargeByVoice: barge,
    send: (text, meta) =>
      new Promise<void>((resolve, reject) => {
        sent.push([text, meta]);
        if (failures > 0) {
          failures -= 1;
          return reject(new Error("not answered"));
        }
        answerOf = (reply) => {
          loop.answer(reply, true);
          resolve();
        };
      }),
    onState: (state) => states.push(state),
    announce: (text) => said.push(text),
    soundTurn: turn,
  });
  return {
    loop,
    mic,
    speaker,
    api,
    hear,
    turn,
    said,
    played,
    sent,
    states,
    setLevel: (db: number) => {
      level = db;
    },
    endPlay: async () => {
      const done = finishPlay;
      finishPlay = null;
      done?.();
      await flush();
    },
    reply: async (text: string) => {
      answerOf?.(text);
      await flush();
    },
  };
}

async function flush() {
  for (let i = 0; i < 10; i += 1) await Promise.resolve();
}

async function tick(ms: number) {
  for (let left = ms; left > 0; left -= 100) {
    jest.advanceTimersByTime(100);
    await flush();
  }
}

/** Says something for a second, then is quiet until the turn ends. */
async function speak(r: Rig, end = 1400) {
  r.setLevel(-70);
  await tick(400);
  r.setLevel(-25);
  await tick(1000);
  r.setLevel(-70);
  await tick(end);
}

beforeEach(() => jest.useFakeTimers());
afterEach(() => jest.useRealTimers());

it("listens, hears, sends, reads the answer sentence by sentence, then listens again", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
  expect(r.said).toEqual(["Listening"]);
  await speak(r);
  expect(r.loop.current.phase).toBe("showing");
  expect(r.loop.current.draft).toBe("I would like a table for two.");
  await tick(800);
  expect(r.sent).toEqual([["I would like a table for two.", {}]]);
  // The first sentence plays while the reply is still being written.
  r.loop.answer("Of course. Inside or", false);
  await flush();
  expect(r.loop.current.phase).toBe("speaking");
  expect(r.played).toEqual(["id:Of course."]);
  expect(r.turn.start).toHaveBeenCalledTimes(1);
  await r.reply("Of course. Inside or outside?");
  await r.endPlay();
  expect(r.played).toEqual(["id:Of course.", "id:Inside or outside?"]);
  expect(r.loop.current.reading).toMatchObject({ at: 1, heard: 1, done: true });
  await r.endPlay();
  expect(r.turn.end).toHaveBeenCalledTimes(1);
  expect(r.loop.current.phase).toBe("listening");
  // The reply is not announced: the voice says it (review 1).
  expect(r.said).toEqual(["Listening", "Listening"]);
});

it("a turn held for checking waits; Send, Say it again and Add to it", async () => {
  const r = rig({ check: true });
  r.loop.on();
  await flush();
  await speak(r);
  expect(r.loop.current.phase).toBe("checking");
  r.loop.setDraft("I would like a table for three.");
  r.loop.addTo();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
  await speak(r);
  expect(r.loop.current.draft).toBe("I would like a table for three. I would like a table for two.");
  r.loop.again();
  await flush();
  await speak(r);
  r.loop.sendChecked();
  await flush();
  expect(r.sent).toEqual([["I would like a table for two.", {}]]);
});

it("can speak first and then listen again, without cutting off a person already heard", async () => {
  const r = rig();
  r.loop.speak("Welcome. Please answer.");
  await flush();
  expect(r.loop.current.phase).toBe("speaking");
  expect(r.played).toEqual(["id:Welcome."]);
  await r.endPlay();
  await r.endPlay();
  expect(r.loop.current.phase).toBe("listening");

  r.setLevel(-70);
  await tick(400);
  r.setLevel(-25);
  await tick(600);
  expect(r.loop.current.phase).toBe("hearing");
  r.loop.speak("Do not interrupt this answer.");
  expect(r.loop.current.phase).toBe("hearing");
  expect(r.played).toHaveLength(2);
});

it("holds the configured number of words, and zero accepts a one-word turn", async () => {
  const held = rig({ heard: "Yes", options: { endSilenceMs: 1200, holdUnderWords: 2 } });
  held.loop.on();
  await flush();
  await speak(held);
  expect(held.loop.current.phase).toBe("checking");

  const accepted = rig({ heard: "Yes", options: { endSilenceMs: 1200, holdUnderWords: 0 } });
  accepted.loop.on();
  await flush();
  await speak(accepted);
  expect(accepted.loop.current.phase).toBe("showing");
});

it("one word is held for checking even with checking off, and nothing heard listens again", async () => {
  const r = rig({ heard: "Hmm" });
  r.loop.on();
  await flush();
  await speak(r);
  expect(r.loop.current.phase).toBe("checking");
  r.hear.mockRejectedValueOnce({ code: "nothing_heard", message: "no words" });
  r.loop.again();
  await flush();
  await speak(r);
  expect(r.loop.current).toMatchObject({ phase: "listening", failure: FAILURES.nothing });
  expect(r.said).toContain(FAILURES.nothing);
});

it("speaking over the answer stops it, keeps the recording as the turn, and says how much was heard", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  await r.reply("Of course. Inside or outside? We have both.");
  await r.endPlay();
  expect(r.loop.current.reading).toMatchObject({ at: 1, heard: 1 });
  // The microphone listened over the answer: a first floor, then the learner speaks.
  await tick(400);
  r.setLevel(-20);
  await tick(400);
  expect(r.speaker.stop).toHaveBeenCalled();
  expect(r.loop.current.phase).toBe("hearing");
  expect(r.loop.current.reading).toMatchObject({ stopped: true, heard: 1 });
  const startsBefore = r.mic.starts;
  r.setLevel(-70);
  await tick(1400);
  expect(r.mic.starts).toBe(startsBefore); // the same recording, not a new one
  await tick(800);
  expect(r.sent[1]).toEqual(["I would like a table for two.", { heardUntil: 1, why: "spoke" }]);
});

it("an answer played with no speech makes no turn", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  await r.reply("Of course.");
  await tick(2000);
  await r.endPlay();
  expect(r.mic.drops).toBe(1); // what the microphone heard of the answer is thrown away
  expect(r.hear).toHaveBeenCalledTimes(1);
  expect(r.loop.current.phase).toBe("listening");
});

it("without barge-in by voice the microphone is closed while the answer plays, and Stop interrupts", async () => {
  const r = rig({ barge: false });
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  const starts = r.mic.starts;
  await r.reply("Of course. Inside or outside?");
  await tick(1000);
  expect(r.mic.starts).toBe(starts);
  r.loop.stop();
  await flush();
  // Said once, and "Listening" is not said over it (review on the web build, 5).
  expect(r.said.slice(-1)).toEqual(["Stopped. Listening"]);
  expect(r.loop.current.phase).toBe("listening");
  expect(r.loop.current.reading).toMatchObject({ stopped: true, heard: 0, why: "stop" });
  // Hear the rest: read from where it stopped, then listening again.
  r.loop.hearRest();
  await flush();
  expect(r.loop.current.phase).toBe("speaking");
  expect(r.played.slice(-1)).toEqual(["id:Of course."]);
});

it("another sound puts it on hold, microphone and all; Mute and Unmute; off stops everything", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  await r.reply("Of course.");
  const halt = r.turn.start.mock.calls[0][0] as () => void;
  halt();
  await flush();
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "sound" });
  expect(r.mic.drops).toBeGreaterThan(0);
  r.loop.resume();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
  r.loop.pause();
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "muted" });
  expect(r.said[r.said.length - 1]).toBe("Muted");
  r.loop.off();
  expect(r.loop.current.phase).toBe("off");
});

it("can close the microphone for another sound without putting voice mode on hold", async () => {
  const r = rig({ options: { endSilenceMs: 1200, holdOnSound: false } });
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  await r.reply("Of course.");
  const halt = r.turn.start.mock.calls[0][0] as () => void;
  halt();
  await flush();
  expect(r.loop.current.phase).toBe("speaking");
  expect(r.mic.drops).toBeGreaterThan(0);
  expect(r.said).not.toContain("On hold");
});

it("2 minutes of silence put it on hold, not 30 s, and a refused microphone says how to allow it", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await tick(30_200);
  expect(r.loop.current.phase).toBe("listening");
  await tick(90_000);
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "idle" });
  r.mic.start.mockRejectedValueOnce({ denied: true });
  r.loop.resume();
  await flush();
  expect(r.loop.current).toMatchObject({ phase: "paused", denied: true, failure: FAILURES.microphone });
});

it("End gives back the words being checked", async () => {
  const r = rig({ check: true });
  r.loop.on();
  await flush();
  await speak(r);
  expect(r.loop.takeDraft()).toBe("I would like a table for two.");
  expect(r.loop.current.phase).toBe("off");
});

it("a sentence the voice cannot read keeps the answer, says so and listens again", async () => {
  const r = rig();
  (r.api.parts as jest.Mock).mockRejectedValueOnce(new Error("502"));
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  await r.reply("Of course.");
  await flush();
  expect(r.loop.current.failure).toBe(FAILURES.voice);
  expect(r.loop.current.phase).toBe("listening");
});

it("a turn that fails to send comes back to the bar, to send again as spoken", async () => {
  const r = rig({ fail: 1 });
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  await flush();
  expect(r.sent).toHaveLength(1);
  expect(r.loop.current).toMatchObject({ phase: "checking", draft: "I would like a table for two.", failure: FAILURES.send });
  expect(r.said).toContain(FAILURES.send);
  r.loop.sendChecked();
  await flush();
  expect(r.sent).toHaveLength(2);
  expect(r.loop.current.phase).toBe("sending");
});

it("hands-free: turn after turn, the answer is read and it listens again, with nothing to press", async () => {
  const r = rig({ barge: false });
  r.loop.on();
  await flush();
  for (const reply of ["Of course.", "Inside or outside?", "Here you are."]) {
    await speak(r);
    await tick(800);
    await r.reply(reply);
    expect(r.loop.current.phase).toBe("speaking");
    await r.endPlay();
    await flush();
    expect(r.loop.current.phase).toBe("listening");
  }
  expect(r.played).toEqual(["id:Of course.", "id:Inside or outside?", "id:Here you are."]);
  expect(r.sent).toHaveLength(3);
  expect(r.states.some((one) => one.phase === "paused")).toBe(false);
});

it("Mute while the answer is read lets it finish, then stays muted; Unmute listens", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  await r.reply("Of course. Inside or outside?");
  r.loop.pause("muted");
  expect(r.loop.current).toMatchObject({ phase: "speaking", muted: true });
  expect(r.speaker.stop).not.toHaveBeenCalled();
  await r.endPlay();
  await r.endPlay();
  await flush();
  expect(r.played).toEqual(["id:Of course.", "id:Inside or outside?"]);
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "muted", muted: false });
  r.loop.resume();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
});

it("on hold while the microphone was starting, the microphone is not left open", async () => {
  const r = rig();
  let started: () => void = () => {};
  r.mic.start.mockImplementationOnce(() => new Promise<void>((resolve) => (started = () => { r.mic.starts += 1; resolve(); })));
  r.loop.on();
  r.loop.pause("left");
  started();
  await flush();
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "left" });
  expect(r.mic.drops).toBe(1);
});

it("every time it starts listening it asks the server to load its ear, so it loads while the learner speaks", async () => {
  const r = rig({ barge: false });
  r.loop.on();
  await flush();
  expect(r.api.warm).toHaveBeenCalledTimes(1);
  await speak(r);
  await tick(800);
  await r.reply("Of course.");
  await r.endPlay();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
  expect(r.api.warm).toHaveBeenCalledTimes(2);
});

it("Mute while the learner is heard ends the turn as Done would, sends it, reads the answer, then stays muted; said once", async () => {
  const r = rig({ barge: false });
  r.loop.on();
  await flush();
  r.setLevel(-70);
  await tick(400);
  r.setLevel(-25);
  await tick(600);
  expect(r.loop.current.phase).toBe("hearing");
  r.loop.pause("muted");
  await flush();
  await tick(1000);
  expect(r.hear).toHaveBeenCalledTimes(1);
  expect(r.sent).toHaveLength(1);
  await r.reply("Of course.");
  expect(r.loop.current).toMatchObject({ phase: "speaking", muted: true });
  await r.endPlay();
  await flush();
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "muted", muted: false });
  expect(r.said.filter((one) => one === "Muted")).toHaveLength(1);
});

it("Mute while the answer is awaited keeps the turn and reads the answer", async () => {
  const r = rig({ barge: false });
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  expect(r.loop.current.phase).toBe("sending");
  r.loop.pause("muted");
  await r.reply("Of course.");
  expect(r.played).toEqual(["id:Of course."]);
  await r.endPlay();
  await flush();
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "muted" });
});

it("what the ear gives with a turn goes with its words, sent again after a failure too, and not with the next turn", async () => {
  const r = rig({ extra: { check: "pr_1" }, fail: 1 });
  r.loop.on();
  await flush();
  await speak(r);
  await tick(800);
  expect(r.sent[0]).toEqual(["I would like a table for two.", { extra: { check: "pr_1" } }]);
  // Sent again from the bar, the words keep it.
  r.loop.sendChecked();
  await flush();
  expect(r.sent[1]).toEqual(["I would like a table for two.", { extra: { check: "pr_1" } }]);
  // A turn whose ear gives nothing more goes without it.
  r.hear.mockResolvedValueOnce({ text: "And a glass of water." });
  await r.reply("Of course.");
  await r.endPlay();
  await flush();
  await speak(r);
  await tick(800);
  expect(r.sent[2]).toEqual(["And a glass of water.", {}]);
});

it("no recording says the microphone failed and listens again; an ear's other failure puts it on hold", async () => {
  const r = rig();
  r.mic.stop.mockResolvedValueOnce(null as never);
  r.loop.on();
  await flush();
  await speak(r);
  expect(r.loop.current).toMatchObject({ phase: "listening", failure: FAILURES.noMicrophone });
  r.hear.mockRejectedValueOnce({ code: "ear_failed", message: "502" });
  await speak(r);
  expect(r.loop.current).toMatchObject({ phase: "paused", paused: "failed", failure: FAILURES.ear });
});

it("the silence that ends a turn is the app's", async () => {
  const r = rig({ options: { endSilenceMs: 1800 } });
  r.loop.on();
  await flush();
  await speak(r, 1500);
  expect(r.loop.current.phase).toBe("hearing");
  await tick(500);
  expect(r.loop.current.phase).toBe("showing");
});

it("no words from the ear listens again as nothing_heard does, and the words being added to wait for the next turn", async () => {
  const r = rig({ check: true });
  r.loop.on();
  await flush();
  await speak(r);
  r.loop.addTo();
  await flush();
  r.hear.mockResolvedValueOnce({ text: "  " });
  await speak(r);
  expect(r.loop.current).toMatchObject({ phase: "listening", failure: FAILURES.nothing });
  expect(r.said).toContain(FAILURES.nothing);
  await speak(r);
  expect(r.loop.current).toMatchObject({ phase: "checking", draft: "I would like a table for two. I would like a table for two." });
});

it("an ear the server lacks, a sound it could not read or a failure puts it on hold", async () => {
  for (const code of ["no_ear", "not_heard", "bad_sound"]) {
    const r = rig();
    r.hear.mockRejectedValueOnce({ code, message: code });
    r.loop.on();
    await flush();
    await speak(r);
    expect(r.loop.current).toMatchObject({ phase: "paused", paused: "failed", failure: FAILURES.ear });
    r.loop.off();
  }
});
