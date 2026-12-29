/* Voice mode's rules, as pure functions: where the person starts and stops speaking, how an answer
 * is cut into the sentences read aloud, and the words the bar says (the app's, in its language).
 *
 * The detector reads the microphone's level (dBFS, every ~100 ms): the first 300 ms set the room's
 * floor; speech starts after 150 ms at 15 dB over it (and over -50 dBFS); it ends after a silence
 * under floor + 8 dB that lasts the app's `endSilenceMs` (people stop longer to find a word in a
 * language they learn). While an answer is read aloud on the web, a barge-in needs 20 dB for
 * 250 ms, since the loudspeaker leaks into the microphone. */

export type Vad = {
  floorMs: number;
  startDb: number;
  startMs: number;
  endDb: number;
  minDb: number;
  bargeDb: number;
  bargeMs: number;
  maxTurnMs: number;
  /** No speech for this long puts the loop on hold (30 s was too short to think). */
  idleMs: number;
  tickMs: number;
};

export const VAD: Vad = {
  floorMs: 300,
  startDb: 15,
  startMs: 150,
  endDb: 8,
  minDb: -50,
  bargeDb: 20,
  bargeMs: 250,
  maxTurnMs: 60_000,
  idleMs: 120_000,
  tickMs: 100,
};

/** What an app chooses for its voice mode. */
export type VoiceOptions = {
  /** The silence that ends a turn. */
  endSilenceMs: number;
  /** "Check before sending" when the person has not chosen. */
  checkByDefault: boolean;
  /** Fewer words than this are held for checking. Zero disables the short-turn hold. */
  holdUnderWords?: number;
  /** Whether the bar offers the control to hear the unread remainder. */
  showHearRest?: boolean;
  /** Whether another app sound puts voice mode on hold. */
  holdOnSound?: boolean;
  /** Whether the bar scrolls itself into view while an answer is read. */
  scrollIntoView?: boolean;
  /** The detector's numbers the app changes (the rest stay `VAD`'s). */
  vad?: Partial<Vad>;
};

/** How long the words heard are shown before they go, when they are not checked. */
export const SHOWN_MS = 800;

export type Detector = {
  began: number;
  samples: number[];
  floor: number | null;
  /** When the level first stood over the start line, in the run that is going on. */
  loudSince: number | null;
  /** When speech began; null before. */
  spokeAt: number | null;
  quietSince: number | null;
};

export type Detected = "none" | "speech" | "end" | "idle" | "cap";

export function newDetector(now: number, floor: number | null = null): Detector {
  return { began: now, samples: [], floor, loudSince: null, spokeAt: null, quietSince: null };
}

const SILENT = -160;

/** One reading of the level. `barge`: an answer is being read aloud (a louder, longer start, and no
 * pause for silence). Pure: the next state, and what happened. */
export function detect(state: Detector, level: number | undefined, now: number, endMs: number, barge = false, vad: Vad = VAD): [Detector, Detected] {
  const db = typeof level === "number" && Number.isFinite(level) ? level : SILENT;
  if (state.floor === null) {
    const samples = [...state.samples, db];
    if (now - state.began < vad.floorMs) return [{ ...state, samples }, "none"];
    const sorted = [...samples].sort((a, b) => a - b);
    const floor = Math.max(sorted[Math.floor(sorted.length / 2)], -90);
    return [{ ...state, samples: [], floor }, "none"];
  }
  if (state.spokeAt === null) {
    const line = Math.max(state.floor + (barge ? vad.bargeDb : vad.startDb), vad.minDb);
    if (db >= line) {
      const since = state.loudSince ?? now;
      if (now - since >= (barge ? vad.bargeMs : vad.startMs)) return [{ ...state, loudSince: since, spokeAt: since, quietSince: null }, "speech"];
      return [{ ...state, loudSince: since }, "none"];
    }
    if (!barge && now - state.began >= vad.idleMs) return [{ ...state, loudSince: null }, "idle"];
    return [{ ...state, loudSince: null }, "none"];
  }
  if (now - state.spokeAt >= vad.maxTurnMs) return [state, "cap"];
  if (db < state.floor + vad.endDb) {
    const since = state.quietSince ?? now;
    return [{ ...state, quietSince: since }, now - since >= endMs ? "end" : "none"];
  }
  return [{ ...state, quietSince: null }, "none"];
}

/** A level as a share of the meter, 0 to 1: -60 dBFS and under is empty, -10 full. */
export function meterShare(level: number | undefined): number {
  if (typeof level !== "number" || !Number.isFinite(level)) return 0;
  return Math.min(1, Math.max(0, (level + 60) / 50));
}

// ---------------------------------------------------------------------------------------------
// Sentences
// ---------------------------------------------------------------------------------------------

const FENCE = /^\s*(```|~~~)/;
const ABBREVIATIONS = new Set(["mr", "mrs", "ms", "dr", "st", "vs", "etc", "e.g", "i.e", "eg", "ie", "no", "sr", "sra", "jr", "p.ej", "approx", "fig"]);

/** The sentences of an answer so far, as they are read aloud: code blocks left out (no code is
 * read), a line's end and a full stop, question or exclamation mark followed by a space end one;
 * "e.g.", "Mr." and a list's "1." do not. With `done` false the last piece, which may still grow,
 * and anything after a code block not yet closed, are held back. The same text always gives the
 * same first sentences, so the ones already read never change. */
export function sentencesOf(text: string, done: boolean): string[] {
  const lines = text.split("\n");
  const kept: string[] = [];
  let inCode = false;
  let fenceAt = -1;
  for (const line of lines) {
    if (FENCE.test(line)) {
      inCode = !inCode;
      if (inCode) fenceAt = kept.length;
      kept.push("");
      continue;
    }
    if (!inCode) kept.push(line);
  }
  // A code block not closed yet: everything from it on waits; the lines before it are ended.
  const held = inCode && !done;
  const lines_ = held ? kept.slice(0, fenceAt) : kept;
  const out: string[] = [];
  const last = lines_.length - 1;
  lines_.forEach((line, index) => {
    out.push(...cutLine(line, held || done || index < last));
  });
  return out.filter((one) => /[\p{L}\p{N}]/u.test(one));
}

function cutLine(line: string, whole: boolean): string[] {
  const pieces: string[] = [];
  let start = 0;
  const ends = /[.!?…]+["'”’)\]]*(?=\s)/g;
  let found: RegExpExecArray | null;
  while ((found = ends.exec(line))) {
    const end = found.index + found[0].length;
    const before = line.slice(start, found.index).trim().split(/\s+/).pop() || "";
    const word = before.replace(/^[("'“‘[]+/, "").toLowerCase();
    if (found[0].startsWith(".") && (ABBREVIATIONS.has(word) || /^\d+$/.test(word) || /^[a-z]$/i.test(word))) continue;
    const piece = line.slice(start, end).trim();
    if (piece) pieces.push(piece);
    start = end;
  }
  const rest = line.slice(start).trim();
  if (rest && whole) pieces.push(rest);
  return pieces;
}

// ---------------------------------------------------------------------------------------------
// Words
// ---------------------------------------------------------------------------------------------

/** Fewer than two words is shown for checking even when checking is off: a cough is never sent. */
export function mustCheck(text: string, underWords = 2): boolean {
  if (underWords <= 0) return false;
  return text.trim().split(/\s+/).filter((word) => /[\p{L}\p{N}]/u.test(word)).length < underWords;
}

export type Phase = "off" | "starting" | "listening" | "hearing" | "writing" | "checking" | "showing" | "sending" | "speaking" | "paused";

/** Why the loop is not listening: the person muted it; the app put it on hold because the screen or
 * the app was left, nothing was heard for long, another sound began, or something failed. */
export type Paused = "muted" | "left" | "idle" | "sound" | "failed";

/** A control's words: what it shows, and its name for a screen reader. */
export type VoiceControl = { label: string; name: string };

/** Every word voice mode shows or says, so each app gives them in its own language. `who`: who
 * answers (a name). */
export type VoiceTexts = {
  /** The state line. */
  line: {
    starting: string;
    listening: string;
    hearing: string;
    writing: string;
    checking: string;
    showing: string;
    answering: (who: string) => string;
    speaking: (who: string, bargeByVoice: boolean) => string;
    speakingMuted: (who: string) => string;
    /** After the line of a turn under way when Mute was pressed. */
    mutedAfter: string;
    muted: string;
    held: Record<Exclude<Paused, "muted">, string>;
  };
  /** Said to a screen reader. */
  said: { listening: string; muted: string; unmuted: string; onHold: string; stopped: string; stoppedListening: string };
  failures: { nothing: string; ear: string; voice: string; microphone: string; noMicrophone: string; send: string };
  controls: {
    /** The bar's name, and the field with the words to check. */
    bar: string;
    draft: string;
    done: VoiceControl;
    stop: (who: string) => VoiceControl;
    mute: VoiceControl;
    unmute: VoiceControl;
    resume: VoiceControl;
    hearRest: (who: string) => VoiceControl;
    end: VoiceControl;
    check: VoiceControl;
    again: VoiceControl;
    addTo: VoiceControl;
    send: VoiceControl;
    openSettings: VoiceControl;
  };
  /** The line under an answer read aloud: no total while it is still being written; after an
   * interruption, where it stopped. */
  reading: (at: number, total: number | null, stopped: boolean) => string;
};

/** English, for an app to start from (its `line.listening` says what to say, as "ask your question"). */
export const VOICE_ENGLISH: VoiceTexts = {
  line: {
    starting: "Starting the microphone…",
    listening: "Listening",
    hearing: "Hearing you…",
    writing: "Writing down what you said…",
    checking: "Check what you said, then send it",
    showing: "Sending what you said…",
    answering: (who) => `${who} is answering…`,
    speaking: (who, bargeByVoice) => `${who} is speaking — ${bargeByVoice ? "talk or press Stop" : "press Stop"} to interrupt`,
    speakingMuted: (who) => `${who} is speaking — muted, so it will not listen after`,
    mutedAfter: "Muted: it will not listen after.",
    muted: "Muted — the microphone is off",
    held: {
      left: "On hold — you left the screen",
      idle: "On hold — nothing heard for 2 minutes",
      sound: "On hold — another sound is playing",
      failed: "On hold",
    },
  },
  said: { listening: "Listening", muted: "Muted", unmuted: "Unmuted", onHold: "On hold", stopped: "Stopped", stoppedListening: "Stopped. Listening" },
  failures: {
    nothing: "I did not hear any words. Say it again.",
    ear: "Could not write down what you said. Try again or type.",
    voice: "The voice did not answer. The reply is written above.",
    microphone: "The microphone is not allowed for this app. Allow it in the phone's settings (in a browser, the site's settings) to talk.",
    noMicrophone: "The microphone could not be started. Try again or type.",
    send: "Could not send what you said. Send it again, or type it.",
  },
  controls: {
    bar: "Voice mode",
    draft: "What you said, to check",
    done: { label: "Done", name: "Done speaking" },
    stop: (who) => ({ label: "Stop", name: `Stop ${who} speaking` }),
    mute: { label: "Mute", name: "Mute the microphone" },
    unmute: { label: "Unmute", name: "Unmute the microphone" },
    resume: { label: "Resume", name: "Resume voice mode" },
    hearRest: (who) => ({ label: "Hear the rest", name: `Hear the rest of what ${who} said` }),
    end: { label: "End", name: "End voice mode and type" },
    check: { label: "Check before sending", name: "Check before sending" },
    again: { label: "Say it again", name: "Say it again" },
    addTo: { label: "Add to it", name: "Add to it" },
    send: { label: "Send", name: "Send what you said" },
    openSettings: { label: "Open settings", name: "Open this app's settings to allow the microphone" },
  },
  reading: (at, total, stopped) => {
    if (stopped) return total ? `Read aloud up to sentence ${at} of ${total}` : `Read aloud up to sentence ${at}`;
    return total ? `Reading aloud, sentence ${at} of ${total}` : `Reading aloud, sentence ${at}`;
  },
};

/** The bar's state line: a text mark and words, never colour alone. `muted`: Mute pressed while a
 * turn is under way. */
export function stateLine(phase: Phase, who: string, texts: VoiceTexts, bargeByVoice: boolean, paused: Paused = "muted", muted = false): { mark: string; words: string } {
  const line = lineOf(phase, who, texts, bargeByVoice, paused, muted);
  // Muted during a turn: the turn goes on, and the bar says it will not listen after.
  return muted && ["writing", "checking", "showing", "sending"].includes(phase) ? { ...line, words: `${line.words} ${texts.line.mutedAfter}` } : line;
}

/** ▶ and ⏸ have an emoji form, which a phone may draw in colour and larger than the word beside them:
 * U+FE0E asks for the text form (ui/DESIGN.md, a status mark in running text). ● and ◌ have none. */
const SPEAKING_MARK = "\u25B6\uFE0E";
const PAUSED_MARK = "\u23F8\uFE0E";

function lineOf(phase: Phase, who: string, texts: VoiceTexts, bargeByVoice: boolean, paused: Paused, muted: boolean): { mark: string; words: string } {
  const words = texts.line;
  switch (phase) {
    case "listening":
      return { mark: "●", words: words.listening };
    case "hearing":
      return { mark: "●", words: words.hearing };
    case "writing":
      return { mark: "◌", words: words.writing };
    case "checking":
      return { mark: "◌", words: words.checking };
    case "showing":
      return { mark: "◌", words: words.showing };
    case "sending":
      return { mark: "◌", words: words.answering(who) };
    case "speaking":
      return { mark: SPEAKING_MARK, words: muted ? words.speakingMuted(who) : words.speaking(who, bargeByVoice) };
    case "paused":
      return { mark: PAUSED_MARK, words: paused === "muted" ? words.muted : words.held[paused] };
    default:
      return { mark: "◌", words: words.starting };
  }
}

/** What is said to a screen reader when the phase changes: only these. */
export function announcedFor(phase: Phase, texts: VoiceTexts, paused?: Paused): string | null {
  if (phase === "listening") return texts.said.listening;
  if (phase === "paused") return paused === "muted" ? texts.said.muted : texts.said.onHold;
  return null;
}
