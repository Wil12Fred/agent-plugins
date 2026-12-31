/* Voice mode's loop: listen, find where the person stops, have the words written down, check them
 * or send them, read the answer aloud sentence by sentence as it comes, let the person speak over
 * it, and listen again. Hands-free: nothing to press between turns; Mute, On hold and End.
 *
 * Plain TypeScript with what it touches handed in (the ear, the speaker, the server's voice, the
 * clock), so its tests drive every step with fakes; `use-voice.ts` gives it the real ones. Every
 * wait is tagged with the loop's generation: Mute, Stop, End or leaving the screen start a new one,
 * and whatever was on its way from before is dropped when it arrives. */

import type { MediaSource } from "../media-types";
import { announcedFor, detect, mustCheck, newDetector, SHOWN_MS, VAD, sentencesOf, type Detector, type Paused, type Phase, type Vad, type VoiceOptions, type VoiceTexts } from "./logic";

/** A recording: on a phone, where its file is; on the web, the recording itself. */
export type Clip = { uri: string; type: string; body?: Blob };

/** What the server's ear wrote down, and whatever else the app's server said of the turn (the
 * loop hands it to `send` untouched). */
export type Heard = { text: string; extra?: unknown };

/** What an ear or the server's voice throws: a code the loop reads, and words for a log. */
export type VoiceError = { code: string; message: string };

/** The codes the loop tells apart: no words in the turn (it listens again; `{ text: "" }` is the same),
 * no recording (the microphone failed; it listens again). Any other code (an ear the server lacks, a
 * sound it could not read, a failure) is a failure of the ear, and puts the loop on hold. */
export const NOTHING_HEARD = "nothing_heard";
export const NO_RECORDING = "no_recording";

/** The server's side of voice mode. */
export type VoiceApi = {
  /** The words heard in a clip; `""` when there were none. Throws a `VoiceError`. */
  hear: (clip: Clip) => Promise<Heard>;
  /** A sentence's parts, to be played in turn (usually one). */
  parts: (sentence: string) => Promise<string[]>;
  source: (id: string) => MediaSource;
  /** Asks the server to load its ear now, so it is ready when the person stops speaking. Never throws. */
  warm?: () => void;
};

/** What hears a turn: started, its level read every tick, then ended (the words) or dropped. The
 * whole clip sent once it ends (`clipEar`) is one; a stream sent while the person speaks is another. */
export type Ear = {
  /** Starts hearing; throws `{ denied: true }` when the microphone is not allowed. */
  start: () => Promise<void>;
  /** The level now, in dBFS. */
  level: () => number | undefined;
  /** Stops, and hands back what was heard. Throws a `VoiceError`. */
  end: () => Promise<Heard>;
  /** Stops and throws away what was heard. */
  drop: () => Promise<void>;
  /** An ear that is a two-way line (WebRTC to the server, STUDY-0238 phase C) also carries the
   * voice back, so a phone's echo canceller has it as its reference, and hears the person over it. */
  voice?: EarVoice;
  /** An ear that finds the end of the turn itself (a server's, by meaning or by silence) says so
   * here: the loop ends the turn then, as if its own detector had. */
  ended?: (listener: () => void) => () => void;
};

/** What speaking over the voice does: nothing; the line holds it, lets a short sound ("mm-hm") go
 * on, and stops it for a longer one, opening the person's turn; or the line only says it would
 * have (`echo`), to check a loudspeaker's echo cancelling. */
export type BargeMode = "off" | "on" | "test";

export type EarVoice = {
  /** The line is up now (an ear may fall back to a clip and leave it). */
  ready: () => boolean;
  /** Plays a part (`VoiceApi.parts`' id) on the line: resolves when heard to its end or stopped,
   * rejects when it cannot be played. */
  play: (id: string) => Promise<void>;
  /** Stops the voice now. */
  hush: () => void;
  barge: (mode: BargeMode) => void;
  /** `barged`: the line stopped the voice and a turn is open on the ear, the person speaking (its
   * level, then `end`, as a turn the loop started). `echo`: in mode "test", the voice came back. */
  on: (event: "barged" | "echo", listener: () => void) => () => void;
  /** A line that reads by itself: follows part `n`, which the server queued on it (`linePart`).
   * `started` is called when it begins to sound; resolves when heard to its end or stopped,
   * rejects when it could not be played. */
  part?: (n: number, started: () => void) => Promise<void>;
};

export type Mic = {
  /** Starts recording; throws `{ denied: true }` when the microphone is not allowed. */
  start: () => Promise<void>;
  /** The level now, in dBFS. */
  level: () => number | undefined;
  /** Stops and hands back the recording. */
  stop: () => Promise<Clip | null>;
  /** Stops and throws the recording away. */
  drop: () => Promise<void>;
};

/** The microphone's clip, sent whole to `hear` once the turn ends. */
export function clipEar(mic: Mic, hear: (clip: Clip) => Promise<Heard>): Ear {
  return {
    start: () => mic.start(),
    level: () => mic.level(),
    end: async () => {
      let clip: Clip | null = null;
      try {
        clip = await mic.stop();
      } catch {
        clip = null;
      }
      if (!clip) throw { code: NO_RECORDING, message: "nothing was recorded" } satisfies VoiceError;
      return hear(clip);
    },
    drop: () => mic.drop(),
  };
}

export type Speaker = {
  /** Resolves when the sound has ended or was stopped; rejects when it cannot be played. */
  play: (source: MediaSource) => Promise<void>;
  stop: () => void;
};

/** Why an answer stopped before its end: the person spoke over it, pressed Stop, or the voice failed. */
export type CutWhy = "spoke" | "stop" | "failed";

/** The answer being read aloud: its sentences so far, the one heard now (-1 before the first),
 * how many were heard to the end, and whether the person stopped it. */
export type Reading = { sentences: string[]; at: number; heard: number; done: boolean; stopped: boolean; why?: CutWhy };

export type { Paused };

export type VoiceState = {
  phase: Phase;
  paused: Paused;
  /** Mute was pressed during a turn: it goes on to its end, then the loop stays muted. */
  muted: boolean;
  /** The microphone's level, dBFS, while it listens. */
  level: number | undefined;
  /** The words heard, while they are checked or shown. */
  draft: string;
  failure: string;
  /** The microphone was refused: the bar offers the phone's settings. */
  denied: boolean;
  reading: Reading | null;
  /** While the answer is read over an ear's line: whether speaking over it stops it (the bar's words). */
  talkOver?: boolean;
};

/** What `send` is told with the words: how much of the last answer was heard when it was cut, and
 * why; `extra`, what the ear gave with the last turn heard (it stays with those words: a send that
 * failed and is tried again from the bar has it too). */
export type SendMeta = { heardUntil?: number; why?: CutWhy; extra?: unknown };

export type LoopDeps = {
  ear: Ear;
  speaker: Speaker;
  api: Pick<VoiceApi, "parts" | "source" | "warm">;
  options: VoiceOptions;
  texts: VoiceTexts;
  /** The microphone stays open while the answer is read, and speaking stops it (the web only). */
  bargeByVoice: boolean;
  /** The owner sends the words; it calls `answer` as the reply comes and resolves once it is all
   * there, or rejects (it shows its own failure). */
  send: (text: string, meta: SendMeta) => Promise<void>;
  onState: (state: VoiceState) => void;
  announce: (text: string) => void;
  /** One sound at a time: told when the answer starts being read, and when it ends. */
  soundTurn?: { start: (stop: () => void) => void; end: (stop: () => void) => void };
  /** Over an ear's line, what speaking over this answer does (headphones, an echo check passed):
   * read when it starts being read and when `routeChanged` is called. Default "off". */
  barge?: () => BargeMode;
  /** An answer read to its end in mode "test": whether the line heard the voice come back; and a
   * barge-in that held no words (an echo then, or a noise). */
  echoed?: (echoed: boolean) => void;
  /** The person spoke over an answer still being written: the owner stops writing it, so the new
   * turn is not queued behind it. */
  cancel?: () => void;
  /** The owner's greeting as voice mode opens (`greet`): an answer nobody asked for aloud, which it
   * gives as any answer (`answer`, or `linePart`/`lineDone`) and resolves once it is all there. */
  greet?: () => Promise<void>;
  now?: () => number;
  setTimer?: (run: () => void, ms: number) => unknown;
  clearTimer?: (timer: unknown) => void;
};

export const VOICE_OFF: VoiceState = { phase: "off", paused: "muted", muted: false, level: undefined, draft: "", failure: "", denied: false, reading: null };
const IDLE = VOICE_OFF;

export class VoiceLoop {
  private state: VoiceState = IDLE;
  private gen = 0;
  private ticker: unknown = null;
  private detector: Detector | null = null;
  private barge = false;
  private micOn = false;
  private prefix = "";
  private heardUntil: number | undefined;
  private cutWhy: CutWhy | undefined;
  /** What the ear gave with the last turn heard, for the next `send`. */
  private extra: unknown;
  /** "Stopped. Listening" was said at once: the next "Listening" is not said over it. */
  private quietListening = false;
  /** "Muted" was said when Mute was pressed during a turn: the muted state that follows is not said again. */
  private quietMute = false;
  private playing = false;
  private parts = new Map<number, Promise<string[]>>();
  /** The line's numbers of the parts the server reads by itself (`linePart`), in order. */
  private lineNs: number[] = [];
  private soundHeld = false;
  /** The answer is read over the ear's line: its barge-in and echo are listened to. */
  private overLine: (() => void) | null = null;
  private trial = false;
  private echo = false;
  /** The turn was opened by the line at a barge-in. */
  private bargedTurn = false;
  /** The answer being written was stopped because the person spoke over it. */
  private cancelled = 0;
  /** Each send's number, so a send stopped by the person is told from a later one. */
  private sends = 0;
  private offEnded: (() => void) | null = null;
  /** The line's barge-in mode for this answer, and whether its voice has begun. */
  private lineMode: BargeMode = "off";
  private lineSounding = false;
  private readonly now: () => number;
  private readonly setTimer: (run: () => void, ms: number) => unknown;
  private readonly clearTimer: (timer: unknown) => void;

  constructor(private readonly deps: LoopDeps) {
    this.now = deps.now ?? (() => Date.now());
    this.setTimer = deps.setTimer ?? ((run, ms) => setTimeout(run, ms));
    this.clearTimer = deps.clearTimer ?? ((timer) => clearTimeout(timer as ReturnType<typeof setTimeout>));
  }

  get current(): VoiceState {
    return this.state;
  }

  private get vad(): Vad {
    const given = this.deps.options.vad;
    return given ? { ...VAD, ...given } : VAD;
  }

  private get failures(): VoiceTexts["failures"] {
    return this.deps.texts.failures;
  }

  // --- what the bar and the owner call -------------------------------------------------------

  on(): void {
    if (this.state.phase !== "off") return;
    this.prefix = "";
    this.heardUntil = undefined;
    this.extra = undefined;
    this.set({ ...IDLE, phase: "starting" });
    void this.listen();
  }

  off(): void {
    this.quietMute = false;
    this.halt();
    this.set(IDLE);
  }

  /** "Mute", by the person, or a hold by the app. Muted while the answer is read, the answer goes on to
   * its end (as Mute in other voice modes: the microphone is what is off), and the loop stays muted. */
  pause(why: Paused = "muted"): void {
    if (this.state.phase === "off" || this.state.phase === "paused") return;
    // Muted with a turn under way, the turn goes on (what was said is never thrown away); the loop
    // stays muted where it would listen again. Hearing, the turn ends as with Done.
    const going: Phase[] = ["hearing", "writing", "showing", "sending", "speaking"];
    if (why === "muted" && going.includes(this.state.phase)) {
      const hearing = this.state.phase === "hearing";
      this.set({ ...this.state, muted: true });
      this.quietMute = true;
      this.say(this.deps.texts.said.muted);
      if (hearing) void this.finishTurn(this.gen);
      else if (this.state.phase === "speaking") {
        void this.dropMic();
        if (this.overLine) {
          this.deps.ear.voice?.barge("off");
          this.trial = false;
          this.set({ ...this.state, talkOver: false });
        }
      }
      return;
    }
    const draft = this.state.phase === "checking" ? this.state.draft : "";
    this.halt();
    this.set({ ...this.state, phase: "paused", paused: why, muted: false, level: undefined, draft });
  }

  /** "Unmute" or "Resume". */
  resume(): void {
    if (this.state.phase !== "paused" && this.state.muted) {
      this.set({ ...this.state, muted: false });
      this.quietMute = false;
      this.say(this.deps.texts.said.unmuted);
      return;
    }
    if (this.state.phase !== "paused") return;
    this.set({ ...this.state, failure: "", denied: false });
    void this.listen();
  }

  /** "Done": the person says the turn is over. */
  done(): void {
    if (this.state.phase === "hearing") void this.finishTurn(this.gen);
  }

  /** Headphones came or went while the answer is read over the ear's line: what speaking over it
   * does is decided again, and the bar says so. */
  routeChanged(): void {
    const voice = this.deps.ear.voice;
    if (this.state.phase !== "speaking" || !this.overLine || !voice?.ready() || this.state.muted) return;
    const mode = this.deps.barge?.() ?? "off";
    if (mode !== "test") this.trial = false;
    this.lineMode = mode;
    voice.barge(mode);
    this.set({ ...this.state, talkOver: mode === "on" && this.lineSounding });
  }

  /** "Stop", by touch: the answer stops, and the app listens again. */
  stop(): void {
    if (this.state.phase !== "speaking") return;
    this.cutReading("stop");
    this.gen += 1;
    this.endSound();
    this.stopTicker();
    if (this.state.muted) {
      this.say(this.deps.texts.said.stopped);
      void this.dropMic();
      this.set({ ...this.state, phase: "paused", paused: "muted", muted: false, level: undefined });
      return;
    }
    this.say(this.deps.texts.said.stoppedListening);
    this.quietListening = true;
    void this.dropMic().then(() => this.listen());
  }

  setDraft(text: string): void {
    if (this.state.phase === "checking") this.set({ ...this.state, draft: text });
  }

  /** "Send", after checking. */
  sendChecked(): void {
    if (this.state.phase !== "checking" || !this.state.draft.trim()) return;
    void this.deliver(this.state.draft.trim(), this.gen);
  }

  /** "Say it again": what was heard is thrown away. */
  again(): void {
    if (this.state.phase !== "checking") return;
    this.prefix = "";
    this.set({ ...this.state, draft: "", muted: false });
    void this.listen();
  }

  /** "Add to it": the next words go after these. */
  addTo(): void {
    if (this.state.phase !== "checking") return;
    this.prefix = this.state.draft.trim();
    this.set({ ...this.state, draft: "", muted: false });
    void this.listen();
  }

  /** "Hear the rest": the sentences of the answer not heard, read from where it stopped. */
  hearRest(): void {
    const reading = this.state.reading;
    if (!reading?.stopped || reading.heard >= reading.sentences.length) return;
    if (this.state.phase !== "listening" && this.state.phase !== "paused") return;
    const gen = ++this.gen;
    this.stopTicker();
    this.heardUntil = undefined;
    this.cutWhy = undefined;
    void this.dropMic().then(() => {
      if (gen !== this.gen) return;
      this.set({ ...this.state, failure: "", reading: { ...reading, stopped: false, why: undefined, done: true } });
      void this.pump(gen);
    });
  }

  /** Have the app speak first, then listen again unless `muted` was requested. */
  speak(text: string, { muted = false }: { muted?: boolean } = {}): void {
    const sentences = sentencesOf(text, true);
    if (!sentences.length) return;
    const phase = this.state.phase;
    if (!["off", "listening", "paused", "speaking"].includes(phase)) return;
    const quiet = muted || this.state.muted || (phase === "paused" && this.state.paused === "muted");
    if (phase === "speaking") this.cutReading("stop");
    this.halt();
    this.parts.clear();
    this.lineNs = [];
    if (quiet) this.quietMute = true;
    this.set({ ...this.state, phase: "sending", muted: quiet, failure: "", denied: false, level: undefined, draft: "", reading: { sentences, at: -1, heard: 0, done: true, stopped: false } });
    void this.pump(this.gen);
  }

  /** Voice mode opens with the owner's greeting (`LoopDeps.greet`): read as any answer, spoken over
   * as one, then the loop listens. A greeting that fails is not the person's: the loop just listens.
   * Only as voice mode starts or listens, before a word is said. */
  greet(): void {
    const greet = this.deps.greet;
    if (!greet || !["starting", "listening"].includes(this.state.phase)) return;
    this.halt();
    const gen = this.gen;
    this.parts.clear();
    this.lineNs = [];
    const mine = ++this.sends;
    this.set({ ...this.state, phase: "sending", draft: "", failure: "", level: undefined, reading: null });
    void greet().then(
      () => {
        if (gen !== this.gen) return;
        const reading = this.state.reading;
        if (!reading) {
          void this.listen();
          return;
        }
        if (!reading.done) this.set({ ...this.state, reading: { ...reading, done: true } });
        void this.pump(gen);
      },
      () => {
        if (gen !== this.gen || this.cancelled === mine) return;
        void this.listen();
      },
    );
  }

  /** The words under check, taken away by "End". */
  takeDraft(): string {
    const draft = this.state.phase === "checking" || this.state.phase === "paused" ? this.state.draft : "";
    this.off();
    return draft;
  }

  /** The server reads the answer over the line by itself (a line that reads, `EarVoice.part`): a
   * part it has queued, `n` its number on the line, `text` its words. No sound is asked for. */
  linePart(n: number, text: string): void {
    if (this.state.phase !== "sending" && this.state.phase !== "speaking") return;
    const reading = this.state.reading ?? { sentences: [], at: -1, heard: 0, done: false, stopped: false };
    if (reading.stopped) return;
    this.lineNs.push(n);
    this.set({ ...this.state, reading: { ...reading, sentences: [...reading.sentences, text], done: false } });
    void this.pump(this.gen);
  }

  /** Every part the server reads is told (`linePart`): once they are heard, the loop listens again. */
  lineDone(): void {
    if (this.state.phase !== "sending" && this.state.phase !== "speaking") return;
    const reading = this.state.reading ?? { sentences: [], at: -1, heard: 0, done: false, stopped: false };
    if (reading.stopped) return;
    this.set({ ...this.state, reading: { ...reading, done: true } });
    void this.pump(this.gen);
  }

  /** The reply as it comes, the whole of it so far; `done` once it is all there. */
  answer(text: string, done: boolean): void {
    if (this.state.phase !== "sending" && this.state.phase !== "speaking") return;
    const reading = this.state.reading ?? { sentences: [], at: -1, heard: 0, done: false, stopped: false };
    if (reading.stopped) return;
    this.set({ ...this.state, reading: { ...reading, sentences: sentencesOf(text, done), done } });
    void this.pump(this.gen);
  }

  // --- listening -------------------------------------------------------------------------------

  private async listen(): Promise<void> {
    if (this.state.muted) {
      // Mute was pressed during the turn: it was said at the press, not again now.
      this.stopTicker();
      this.set({ ...this.state, phase: "paused", paused: "muted", muted: false, level: undefined });
      return;
    }
    const gen = ++this.gen;
    // The server's ear loads while the person speaks, not after (it unloads when idle; repeated asks
    // are harmless, the server keeps one load).
    this.deps.api.warm?.();
    this.stopTicker();
    this.barge = false;
    this.bargedTurn = false;
    try {
      if (!this.micOn) {
        await this.deps.ear.start();
        this.micOn = true;
        // Paused, stopped or left while it started: the microphone is not left open.
        if (gen !== this.gen) {
          void this.dropMic();
          return;
        }
      }
    } catch (failed) {
      if (gen !== this.gen) return;
      const denied = Boolean((failed as { denied?: boolean } | null)?.denied);
      const why = denied ? this.failures.microphone : this.failures.noMicrophone;
      this.say(why);
      this.set({ ...this.state, phase: "paused", paused: "failed", denied, failure: why });
      return;
    }
    if (gen !== this.gen) return;
    this.detector = newDetector(this.now());
    this.set({ ...this.state, phase: "listening", level: undefined, draft: "", talkOver: undefined });
    this.watchEnd(gen);
    this.startTicker(gen);
  }

  /** The ear's own end of the turn, when it has one, for this turn. */
  private watchEnd(gen: number): void {
    this.offEnded?.();
    this.offEnded =
      this.deps.ear.ended?.(() => {
        if (gen === this.gen && (this.state.phase === "listening" || this.state.phase === "hearing")) void this.finishTurn(gen);
      }) ?? null;
  }

  /** While an answer is read aloud on the web, the microphone listens for the person to speak over it. */
  private async listenOver(gen: number): Promise<void> {
    const voice = this.deps.ear.voice;
    if (this.overLine && voice) {
      // Read over the line: the line holds the voice when the person speaks over it, and stops it
      // unless it was short (a barge-in decided where the sound is, within 300 ms).
      const mode = this.state.muted ? "off" : (this.deps.barge?.() ?? "off");
      this.trial = mode === "test";
      this.echo = false;
      this.lineMode = mode;
      voice.barge(mode);
      // Said once the voice is being read: before its first sound, speech over it does nothing.
      this.set({ ...this.state, talkOver: false });
      return;
    }
    if (!this.deps.bargeByVoice || this.micOn || this.state.muted) return;
    try {
      await this.deps.ear.start();
      this.micOn = true;
    } catch {
      return; // no barge-in by voice then; Stop still works
    }
    if (gen !== this.gen || this.state.phase !== "speaking" || this.state.muted) {
      void this.dropMic();
      return;
    }
    this.barge = true;
    this.detector = newDetector(this.now());
    this.startTicker(gen);
  }

  private startTicker(gen: number): void {
    this.stopTicker();
    const vad = this.vad;
    const tick = () => {
      if (gen !== this.gen || !this.detector) return;
      const level = this.deps.ear.level();
      const [next, heard] = detect(this.detector, level, this.now(), this.deps.options.endSilenceMs, this.barge, vad);
      this.detector = next;
      if (heard === "speech") {
        if (this.barge) this.interrupted();
        this.set({ ...this.state, phase: "hearing", level, failure: "" });
      } else if (heard === "end" || heard === "cap") {
        void this.finishTurn(gen);
        return;
      } else if (heard === "idle") {
        this.halt();
        this.set({ ...this.state, phase: "paused", paused: "idle", level: undefined });
        return;
      } else if (this.state.phase === "listening" || this.state.phase === "hearing") {
        this.set({ ...this.state, level });
      }
      this.ticker = this.setTimer(tick, vad.tickMs);
    };
    this.ticker = this.setTimer(tick, vad.tickMs);
  }

  private stopTicker(): void {
    if (this.ticker !== null) this.clearTimer(this.ticker);
    this.ticker = null;
  }

  /** The person spoke over the answer: it stops, and this recording goes on as their turn. */
  private interrupted(): void {
    // An answer still being written stops too (review on the web build), and is left behind.
    if (this.state.reading && !this.state.reading.done && this.deps.cancel) {
      // Its send will fail for being stopped: that is not the person's failure to send.
      this.cancelled = this.sends;
      this.deps.cancel();
    }
    this.cutReading("spoke");
    this.barge = false;
    this.endSound();
  }

  private cutReading(why: CutWhy): void {
    this.deps.speaker.stop();
    if (this.overLine) this.deps.ear.voice?.hush();
    this.trial = false;
    this.playing = false;
    const reading = this.state.reading;
    if (reading && !(reading.done && reading.heard >= reading.sentences.length)) {
      this.heardUntil = reading.heard;
      this.cutWhy = why;
      this.set({ ...this.state, reading: { ...reading, stopped: true, why } });
    }
  }

  private async finishTurn(gen: number): Promise<void> {
    if (gen !== this.gen) return;
    this.offEnded?.();
    this.offEnded = null;
    this.stopTicker();
    this.set({ ...this.state, phase: "writing", level: undefined });
    this.extra = undefined;
    // Ending, the ear is no longer one to drop.
    this.micOn = false;
    let heard: Heard;
    try {
      heard = await this.deps.ear.end();
    } catch (failed) {
      if (gen !== this.gen) return;
      const code = (failed as { code?: unknown } | null)?.code;
      if (code === NO_RECORDING) return this.failedHearing(gen, this.failures.noMicrophone);
      const nothing = code === NOTHING_HEARD;
      if (nothing && this.bargedTurn) this.deps.echoed?.(true);
      return this.failedHearing(gen, nothing ? this.failures.nothing : this.failures.ear, !nothing);
    }
    if (gen !== this.gen) return;
    const text = (heard?.text ?? "").trim();
    // No words is `nothing_heard`, however the ear says it (a server may answer 200 with ""): it
    // listens again, and the words being added to ("Add to it") wait for the next turn.
    if (!text) return this.failedHearing(gen, this.failures.nothing);
    this.extra = heard?.extra;
    const words = [this.prefix, text].filter(Boolean).join(" ");
    this.prefix = "";
    if (mustCheck(words, this.deps.options.holdUnderWords ?? 2)) {
      this.set({ ...this.state, phase: "checking", draft: words });
      return;
    }
    this.set({ ...this.state, phase: "showing", draft: words });
    this.setTimer(() => {
      if (gen === this.gen && this.state.phase === "showing") void this.deliver(words, gen);
    }, SHOWN_MS);
  }

  private failedHearing(gen: number, why: string, pause = false): void {
    if (gen !== this.gen) return;
    this.say(why);
    if (pause) {
      this.set({ ...this.state, phase: "paused", paused: "failed", failure: why });
      return;
    }
    this.set({ ...this.state, failure: why });
    void this.listen();
  }

  // --- the answer ------------------------------------------------------------------------------

  private async deliver(text: string, gen: number): Promise<void> {
    if (gen !== this.gen) return;
    const cut: SendMeta = this.heardUntil === undefined ? {} : { heardUntil: this.heardUntil, ...(this.cutWhy ? { why: this.cutWhy } : {}) };
    // What the ear gave goes with the words: once, or again when they are sent again after a failure.
    const meta: SendMeta = this.extra === undefined ? cut : { ...cut, extra: this.extra };
    this.heardUntil = undefined;
    this.cutWhy = undefined;
    this.extra = undefined;
    this.parts.clear();
    this.lineNs = [];
    const mine = ++this.sends;
    this.set({ ...this.state, phase: "sending", draft: "", failure: "", reading: null });
    try {
      await this.deps.send(text, meta);
    } catch {
      if (gen !== this.gen) return;
      // Stopped because the person spoke over it: their turn goes on.
      if (this.cancelled === mine) return;
      // The words come back to the bar, so Send tries them again as spoken.
      this.halt();
      this.heardUntil = cut.heardUntil;
      this.cutWhy = cut.why;
      this.extra = meta.extra;
      this.say(this.failures.send);
      this.set({ ...this.state, phase: "checking", draft: text, failure: this.failures.send });
      return;
    }
    if (gen !== this.gen) return;
    const reading = this.state.reading;
    if (!reading) {
      // The owner gave no words to read: listen again.
      void this.listen();
      return;
    }
    if (!reading.done) this.set({ ...this.state, reading: { ...reading, done: true } });
    void this.pump(gen);
  }

  private partsOf(index: number, sentence: string): Promise<string[]> {
    let found = this.parts.get(index);
    if (!found) {
      found = this.deps.api.parts(sentence);
      found.catch(() => undefined);
      this.parts.set(index, found);
    }
    return found;
  }

  /** Reads the next sentence when none is being read; listens again after the last. */
  private async pump(gen: number): Promise<void> {
    if (this.playing || gen !== this.gen) return;
    const reading = this.state.reading;
    if (!reading || reading.stopped) return;
    const next = reading.heard;
    if (next >= reading.sentences.length) {
      if (reading.done) this.finishReading(gen);
      return;
    }
    this.playing = true;
    const n = this.lineNs[next];
    const speaking = () => {
      if (gen !== this.gen || this.state.phase === "speaking") return;
      this.set({ ...this.state, phase: "speaking" });
      this.holdSound();
      this.watchLine();
      void this.listenOver(gen);
    };
    // Read by the line itself: speaking once its voice begins (until then the answer is awaited).
    if (n === undefined) speaking();
    this.set({ ...this.state, reading: { ...(this.state.reading as Reading), at: next } });
    // The next sentence's sound is asked for while this one is heard.
    if (n === undefined && next + 1 < reading.sentences.length) void this.partsOf(next + 1, reading.sentences[next + 1]);
    try {
      const voice = this.deps.ear.voice;
      if (n !== undefined) {
        if (!voice?.part) throw new Error("the line does not read");
        await voice.part(n, () => {
          speaking();
          if (!this.lineSounding) {
            this.lineSounding = true;
            if (this.lineMode === "on" && !this.state.muted) this.set({ ...this.state, talkOver: true });
          }
        });
      }
      const ids = n === undefined ? await this.partsOf(next, reading.sentences[next]) : [];
      for (const id of ids) {
        if (gen !== this.gen || this.state.reading?.stopped) return;
        const voice = this.overLine ? this.deps.ear.voice : undefined;
        if (voice?.ready()) {
          if (!this.lineSounding) {
            this.lineSounding = true;
            if (this.lineMode === "on" && !this.state.muted) this.set({ ...this.state, talkOver: true });
          }
          await voice.play(id);
        }
        else await this.deps.speaker.play(this.deps.api.source(id));
      }
    } catch {
      if (gen !== this.gen) return;
      this.playing = false;
      this.say(this.failures.voice);
      this.endSound();
      this.set({ ...this.state, failure: this.failures.voice, reading: { ...(this.state.reading as Reading), stopped: true, why: "failed" } });
      if (this.state.muted) {
        void this.dropMic();
        this.set({ ...this.state, phase: "paused", paused: "muted", muted: false });
        return;
      }
      void this.dropMic().then(() => this.listen());
      return;
    }
    if (gen !== this.gen || this.state.reading?.stopped) return;
    this.playing = false;
    const now = this.state.reading as Reading;
    this.set({ ...this.state, reading: { ...now, heard: next + 1 } });
    void this.pump(gen);
  }

  private finishReading(gen: number): void {
    if (gen !== this.gen) return;
    this.endSound();
    if (this.trial) {
      this.trial = false;
      this.deps.echoed?.(this.echo);
    }
    this.unwatchLine();
    // The microphone heard the answer itself: that recording is not a turn.
    void this.dropMic().then(() => {
      if (gen !== this.gen) return;
      if (this.state.muted) this.set({ ...this.state, phase: "paused", paused: "muted", muted: false, level: undefined });
      else void this.listen();
    });
  }

  // --- the rest -------------------------------------------------------------------------------

  private holdSound(): void {
    if (this.soundHeld) return;
    this.soundHeld = true;
    this.deps.soundTurn?.start(this.otherSound);
  }

  private endSound(): void {
    if (!this.soundHeld) return;
    this.soundHeld = false;
    this.deps.soundTurn?.end(this.otherSound);
  }

  /** Another sound of the app began: by default voice mode is put on hold; otherwise its microphone
   * closes until that sound ends, so what it plays is not heard as a turn. */
  private readonly otherSound: (() => void) & { resume?: () => void } = () => {
    this.soundHeld = false;
    if (this.deps.options.holdOnSound ?? true) this.pause("sound");
    else {
      this.stopTicker();
      this.otherSound.resume = () => {
        this.otherSound.resume = undefined;
        if (this.state.phase === "listening" || this.state.phase === "hearing") void this.listen();
        else if (this.state.phase === "speaking") void this.listenOver(this.gen);
      };
      void this.dropMic();
    }
  };

  private async dropMic(): Promise<void> {
    this.offEnded?.();
    this.offEnded = null;
    this.stopTicker();
    this.barge = false;
    if (!this.micOn) return;
    this.micOn = false;
    try {
      await this.deps.ear.drop();
    } catch {
      /* already stopped */
    }
  }

  private halt(): void {
    this.gen += 1;
    this.stopTicker();
    this.deps.speaker.stop();
    if (this.overLine) {
      this.deps.ear.voice?.hush();
      this.deps.ear.voice?.barge("off");
    }
    this.unwatchLine();
    this.trial = false;
    this.playing = false;
    this.endSound();
    void this.dropMic();
  }

  /** When the ear is a line that is up, the answer is read over it, and its barge-in is listened to. */
  private watchLine(): void {
    this.unwatchLine();
    const voice = this.deps.ear.voice;
    if (!voice?.ready()) return;
    this.lineSounding = false;
    this.lineMode = "off";
    const offBarged = voice.on("barged", () => this.barged());
    const offEcho = voice.on("echo", () => {
      this.echo = true;
    });
    this.overLine = () => {
      offBarged();
      offEcho();
    };
  }

  private unwatchLine(): void {
    this.overLine?.();
    this.overLine = null;
  }

  /** The line stopped the answer and opened a turn with what the person is saying: it is theirs. */
  private barged(): void {
    if (this.state.phase !== "speaking") return;
    this.interrupted();
    this.unwatchLine();
    // The answer's own waits are left behind.
    const gen = ++this.gen;
    this.bargedTurn = true;
    this.micOn = true;
    this.detector = newDetector(this.now());
    this.set({ ...this.state, phase: "hearing", level: undefined, failure: "", talkOver: undefined });
    this.watchEnd(gen);
    this.startTicker(gen);
  }

  private say(text: string): void {
    this.deps.announce(text);
  }

  private set(given: VoiceState): void {
    // Stopped, the loop is no longer "muted after this turn": it is muted, on hold or off.
    const next = given.muted && (given.phase === "paused" || given.phase === "off") ? { ...given, muted: false } : given;
    const before = this.state.phase;
    this.state = next;
    if (next.phase !== before) {
      const texts = this.deps.texts;
      const said = next.phase === "paused" ? null : announcedFor(next.phase, texts);
      const quiet = next.phase === "listening" && this.quietListening;
      if (next.phase === "listening") this.quietListening = false;
      const why = next.phase === "paused" ? announcedFor(next.phase, texts, next.paused) : said;
      // Said for Mute and for a hold after silence only: a failure says its own words, another sound
      // is the person's own Play, and a screen left is not there to hear it.
      const heard = next.phase !== "paused" || next.paused === "muted" || next.paused === "idle";
      const saidAlready = next.phase === "paused" && next.paused === "muted" && this.quietMute;
      if (next.phase === "paused") this.quietMute = false;
      if (why && !quiet && heard && !saidAlready) this.say(why);
    }
    this.deps.onState(next);
  }
}
