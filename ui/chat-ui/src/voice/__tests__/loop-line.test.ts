/* Voice mode's loop with an ear that is a two-way line (`Ear.voice`, STUDY-0238 phase C): the answer
 * is read over the line, the line decides the barge-in (a turn opened by it is the person's), the
 * loudspeaker's echo check, an answer still being written stops when spoken over, and headphones
 * coming or going decide again. A fake line and clock. */

import { VOICE_ENGLISH, type VoiceOptions } from "../logic";
import { VoiceLoop, type BargeMode, type Ear, type Heard, type SendMeta, type VoiceApi } from "../loop";

const TUTOR: VoiceOptions = { endSilenceMs: 1200 };

function lineEar() {
  let level = -70;
  let words: Heard = { text: "I would like a table for two." };
  const listeners = { barged: new Set<() => void>(), echo: new Set<() => void>() };
  const enders = new Set<() => void>();
  const played: string[] = [];
  const modes: BargeMode[] = [];
  let ends: (() => void)[] = [];
  const followed: number[] = [];
  const starts: (() => void)[] = [];
  let up = true;
  const ear: Ear & { starts: number; hushes: number } = {
    starts: 0,
    hushes: 0,
    start: async () => void (ear.starts += 1),
    level: () => level,
    end: async () => words,
    drop: async () => {},
    ended: (listener) => (enders.add(listener), () => enders.delete(listener)),
    voice: {
      ready: () => up,
      play: (id) =>
        new Promise<void>((resolve) => {
          played.push(id);
          ends.push(resolve);
        }),
      hush: () => {
        ear.hushes += 1;
        for (const one of ends.splice(0)) one();
      },
      barge: (mode) => void modes.push(mode),
      part: (n, started) =>
        new Promise<void>((resolve) => {
          followed.push(n);
          starts.push(started);
          ends.push(resolve);
        }),
      on: (event, listener) => {
        listeners[event].add(listener);
        return () => listeners[event].delete(listener);
      },
    },
  };
  return {
    ear,
    played,
    followed,
    startPart: async () => {
      starts.shift()?.();
      await flush();
    },
    modes,
    setLevel: (db: number) => (level = db),
    say: (text: string) => (words = { text }),
    down: () => (up = false),
    endPart: async () => {
      ends.shift()?.();
      await flush();
    },
    tell: (event: "barged" | "echo") => listeners[event].forEach((one) => one()),
    end: () => enders.forEach((one) => one()),
  };
}

function rig({ mode = "on" as BargeMode, greet }: { mode?: BargeMode; greet?: () => Promise<void> } = {}) {
  const line = lineEar();
  const sent: [string, SendMeta][] = [];
  const echoes: boolean[] = [];
  const cancels: number[] = [];
  let modeNow = mode;
  let answerOf: ((text: string, done: boolean) => void) | null = null;
  const speaker = { play: jest.fn(async () => {}), stop: jest.fn() };
  const api: Pick<VoiceApi, "parts" | "source" | "warm"> = { parts: jest.fn(async (sentence: string) => [`id:${sentence}`]), source: (id: string) => ({ uri: id }), warm: jest.fn() };
  const loop = new VoiceLoop({
    ear: line.ear,
    speaker,
    api,
    options: TUTOR,
    texts: VOICE_ENGLISH,
    bargeByVoice: false,
    send: (text, meta) =>
      new Promise<void>((resolve) => {
        sent.push([text, meta]);
        answerOf = (reply, done) => {
          loop.answer(reply, done);
          if (done) resolve();
        };
      }),
    onState: () => {},
    announce: () => {},
    barge: () => modeNow,
    echoed: (heard) => echoes.push(heard),
    cancel: () => cancels.push(1),
    greet,
  });
  return { loop, line, speaker, sent, echoes, cancels, setMode: (next: BargeMode) => (modeNow = next), reply: async (text: string, done = true) => (answerOf?.(text, done), await flush()) };
}

async function flush() {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
}

async function tick(ms: number) {
  for (let left = ms; left > 0; left -= 100) {
    jest.advanceTimersByTime(100);
    await flush();
  }
}

/** A turn: the room, a second of speech, then quiet until the loop ends it. */
async function speak(r: ReturnType<typeof rig>) {
  r.line.setLevel(-70);
  await tick(400);
  r.line.setLevel(-25);
  await tick(1000);
  r.line.setLevel(-70);
  await tick(1400);
  await tick(800);
}

beforeEach(() => jest.useFakeTimers());
afterEach(() => jest.useRealTimers());

it("the answer is read over the line, with the line's barge-in on, and the player is not used", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await r.reply("Of course. Inside or outside?");
  expect(r.loop.current).toMatchObject({ phase: "speaking", talkOver: true });
  expect(r.line.modes.at(-1)).toBe("on");
  expect(r.line.played).toEqual(["id:Of course."]);
  await r.line.endPart();
  await r.line.endPart();
  expect(r.line.played).toEqual(["id:Of course.", "id:Inside or outside?"]);
  expect(r.speaker.play).not.toHaveBeenCalled();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
  expect(r.line.ear.starts).toBe(2);
});

it("the line's barge-in: the answer stops, its turn is the person's, and how much was heard goes with it", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await r.reply("Of course. Inside or outside? We have both.");
  await r.line.endPart();
  const starts = r.line.ear.starts;
  r.line.tell("barged");
  await flush();
  expect(r.loop.current.phase).toBe("hearing");
  expect(r.loop.current.reading).toMatchObject({ heard: 1, stopped: true, why: "spoke" });
  expect(r.line.ear.starts).toBe(starts);
  r.line.say("Inside, please.");
  await speak(r);
  expect(r.sent.at(-1)).toEqual(["Inside, please.", { heardUntil: 1, why: "spoke" }]);
});

it("spoken over while the answer is still written: the owner stops writing it, and the rest changes nothing", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await r.reply("Of course. Inside or", false);
  expect(r.loop.current.phase).toBe("speaking");
  r.line.tell("barged");
  await flush();
  expect(r.cancels).toEqual([1]);
  r.loop.answer("Of course. Inside or outside?", true);
  await flush();
  expect(r.loop.current.phase).toBe("hearing");
});

it("on a loudspeaker not checked yet, an answer read to its end is a trial; an echo counts", async () => {
  const r = rig({ mode: "test" });
  r.loop.on();
  await flush();
  await speak(r);
  await r.reply("Of course.");
  expect(r.loop.current.talkOver).toBe(false);
  await r.line.endPart();
  expect(r.echoes).toEqual([false]);
  await speak(r);
  await r.reply("Good.");
  r.line.tell("echo");
  await r.line.endPart();
  expect(r.echoes).toEqual([false, true]);
});

it("the bar promises talking over only once the voice is being read", async () => {
  const r = rig();
  let release: (() => void) | null = null;
  (r.loop as unknown as { deps: { api: { parts: (s: string) => Promise<string[]> } } }).deps.api.parts = (sentence) =>
    new Promise((resolve) => (release = () => resolve([`id:${sentence}`])));
  r.loop.on();
  await flush();
  await speak(r);
  await r.reply("Of course.");
  expect(r.loop.current).toMatchObject({ phase: "speaking", talkOver: false });
  (release as unknown as () => void)();
  await flush();
  expect(r.loop.current.talkOver).toBe(true);
});

it("headphones in or out while the answer is read: it is decided again", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await r.reply("Of course.");
  expect(r.loop.current.talkOver).toBe(true);
  r.setMode("test");
  r.loop.routeChanged();
  expect(r.loop.current.talkOver).toBe(false);
  expect(r.line.modes.at(-1)).toBe("test");
});

it("Stop hushes the line; Mute turns its barge-in off; a line that is down reads on the player", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  await r.reply("Of course. Inside or outside?");
  r.loop.pause("muted");
  expect(r.line.modes.at(-1)).toBe("off");
  expect(r.loop.current.talkOver).toBe(false);
  r.loop.resume();
  r.loop.stop();
  expect(r.line.ear.hushes).toBeGreaterThan(0);
  const down = rig();
  down.line.down();
  down.loop.on();
  await flush();
  await speak(down);
  await down.reply("Of course.");
  expect(down.speaker.play).toHaveBeenCalledWith({ uri: "id:Of course." });
  expect(down.line.played).toEqual([]);
});

it("the ear's own end of the turn ends it, a barged turn's too", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  r.line.setLevel(-70);
  await tick(400);
  r.line.setLevel(-25);
  await tick(600);
  expect(r.loop.current.phase).toBe("hearing");
  r.line.end();
  await flush();
  expect(r.loop.current.phase).toBe("showing");
  await tick(800);
  await r.reply("Of course. Inside or outside?");
  r.line.tell("barged");
  await flush();
  r.line.say("Inside, please.");
  r.line.end();
  await flush();
  await tick(800);
  expect(r.sent.at(-1)?.[0]).toBe("Inside, please.");
});

it("on the web's own barge-in too, an answer still written stops, and its stopped send is not a failure", async () => {
  let level = -70;
  const sent: string[] = [];
  let pending: { reject: (why: Error) => void } | null = null;
  const ear: Ear = { start: async () => {}, level: () => level, end: async () => ({ text: "Inside, please." }), drop: async () => {} };
  const speaker = { play: jest.fn(() => new Promise<void>(() => {})), stop: jest.fn() };
  const loop: VoiceLoop = new VoiceLoop({
    ear,
    speaker,
    api: { parts: async (sentence: string) => [`id:${sentence}`], source: (id: string) => ({ uri: id }) },
    options: TUTOR,
    texts: VOICE_ENGLISH,
    bargeByVoice: true,
    send: (text) =>
      new Promise<void>((_, reject) => {
        sent.push(text);
        pending = { reject };
        if (sent.length === 1) loop.answer("Of course. Inside or", false);
      }),
    onState: () => {},
    announce: () => {},
    cancel: () => pending?.reject(new Error("stopped")),
  });
  loop.on();
  await flush();
  await tick(400);
  level = -25;
  await tick(1000);
  level = -70;
  await tick(2300);
  expect(loop.current.phase).toBe("speaking");
  await tick(400);
  level = -20;
  await tick(400);
  expect(loop.current.phase).toBe("hearing");
  await flush();
  expect(loop.current.failure).toBe("");
  level = -70;
  await tick(2300);
  expect(sent).toEqual(["Inside, please.", "Inside, please."]);
});

it("a line that reads: the server's parts are followed, no sound is asked for, and speaking begins with the voice", async () => {
  const r = rig();
  r.loop.on();
  await flush();
  await speak(r);
  expect(r.loop.current.phase).toBe("sending");
  r.loop.linePart(100001, "Of course.");
  r.loop.linePart(100002, "Inside or outside?");
  await flush();
  expect(r.line.followed).toEqual([100001]);
  expect(r.loop.current.phase).toBe("sending");
  await r.line.startPart();
  expect(r.loop.current).toMatchObject({ phase: "speaking", talkOver: true });
  await r.line.endPart();
  expect(r.line.followed).toEqual([100001, 100002]);
  await r.line.startPart();
  r.loop.lineDone();
  await r.line.endPart();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
  expect(r.line.played).toEqual([]);
  expect(r.speaker.play).not.toHaveBeenCalled();
});

it("opens with the owner's greeting, read over the line as an answer, then listens; nothing is sent", async () => {
  let given: (() => void) | null = null;
  const r = rig({ greet: () => new Promise<void>((resolve) => (given = resolve)) });
  r.loop.on();
  r.loop.greet();
  await flush();
  expect(r.loop.current.phase).toBe("sending");
  r.loop.linePart(100001, "Hi Ana, what shall we practise?");
  await flush();
  await r.line.startPart();
  expect(r.loop.current.phase).toBe("speaking");
  r.loop.lineDone();
  given!();
  await r.line.endPart();
  await flush();
  expect(r.loop.current.phase).toBe("listening");
  expect(r.sent).toEqual([]);
});

it("a greeting that fails is not the person's: the loop just listens", async () => {
  const r = rig({ greet: async () => Promise.reject(new Error("no tutor")) });
  r.loop.on();
  r.loop.greet();
  await flush();
  await flush();
  expect(r.loop.current).toMatchObject({ phase: "listening", failure: "" });
});

it("without a greeting to give, greet does nothing", async () => {
  const r = rig();
  r.loop.on();
  r.loop.greet();
  await flush();
  expect(r.loop.current.phase).not.toBe("sending");
});
