/* Voice mode on a screen: the loop with the real microphone and speaker, its state for the bar, and
 * "Check before sending", kept where the app keeps it.
 *
 * The microphone is the one the voice notes use (expo-audio), with level metering on. On the web the
 * browser is asked for echo cancellation, so the answer read aloud is not heard as the person; a
 * phone's microphone stays closed while the answer is read. */

import { createAudioPlayer, getRecordingPermissionsAsync, RecordingPresets, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder, type AudioPlayer } from "expo-audio";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppState, Platform } from "react-native";

import { FETCH_SOUND, keep } from "../keep";
import { soundTurn } from "../Media";
import type { MediaSource } from "../media-types";
import type { VoiceOptions, VoiceTexts } from "./logic";
import { clipEar, VOICE_OFF, VoiceLoop, type BargeMode, type Clip, type Ear, type Mic, type SendMeta, type Speaker, type VoiceApi, type VoiceState } from "./loop";

/** Barge-in by voice: the web's echo-cancelled microphone only. */
export const BARGE_BY_VOICE = Platform.OS === "web";

/** Read when the recorder is made: a test that mocks expo-audio may give no presets. */
const options = () => ({ ...(RecordingPresets?.HIGH_QUALITY ?? {}), isMeteringEnabled: true });

let shimmed = false;
/** expo-audio asks the browser for `{audio: true}`; voice mode asks for echo cancellation and noise
 * suppression by name, so they are on whatever the browser's default. Voice notes get them too. */
function askForEchoCancellation(): void {
  const devices = (globalThis as { navigator?: { mediaDevices?: MediaDevices } }).navigator?.mediaDevices;
  if (shimmed || !devices?.getUserMedia) return;
  shimmed = true;
  const original = devices.getUserMedia.bind(devices);
  devices.getUserMedia = (constraints?: MediaStreamConstraints) => {
    const audio = constraints?.audio;
    if (audio === true || (audio && typeof audio === "object" && !("echoCancellation" in audio))) {
      const asked = audio === true ? {} : audio;
      return original({ ...constraints, audio: { ...asked, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    }
    return original(constraints);
  };
}

/** While the phone's permission request is open, and a moment after: Android shows it as an activity of
 * its own, so the app is "background" for an instant, and that is not the person leaving. */
const asking = { until: 0, open: false };
const ASK_GRACE_MS = 1500;
export function askingForMicrophone(now = Date.now()): boolean {
  return asking.open || now < asking.until;
}

/** Asked only when not already allowed: on Android expo-audio's request starts the system's permission
 * activity even when it is granted, and the app goes to the background and back each time. */
export async function microphoneAllowed(): Promise<boolean> {
  const had = await getRecordingPermissionsAsync().catch(() => null);
  if (had?.granted) return true;
  asking.open = true;
  try {
    return (await requestRecordingPermissionsAsync()).granted;
  } finally {
    asking.open = false;
    asking.until = Date.now() + ASK_GRACE_MS;
  }
}

/** A part the phone's player never starts (no audio focus, a source it cannot open and says nothing
 * about) is a failure after this long, not a bar left on "speaking". */
export const NEVER_STARTED_MS = 15_000;

/** The microphone, recording a clip with its level. */
export function useMic(): Mic {
  // The loop lives as long as the screen: it reaches the recorder through a ref.
  const [asked] = useState(options);
  const made = useAudioRecorder(asked as Parameters<typeof useAudioRecorder>[0]);
  const now = useRef(made);
  now.current = made;
  return useMemo<Mic>(() => {
    const recorder = {
      prepareToRecordAsync: () => now.current.prepareToRecordAsync(),
      record: () => now.current.record(),
      stop: () => now.current.stop(),
      getStatus: () => now.current.getStatus(),
      get uri() {
        return now.current.uri;
      },
    };
    return {
      start: async () => {
        if (Platform.OS === "web") askForEchoCancellation();
        if (!(await microphoneAllowed())) throw { denied: true };
        await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
        await recorder.prepareToRecordAsync();
        recorder.record();
      },
      level: () => recorder.getStatus().metering,
      stop: async (): Promise<Clip | null> => {
        await recorder.stop();
        if (Platform.OS !== "web") await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true });
        const uri = recorder.uri;
        if (!uri) return null;
        if (Platform.OS !== "web") return { uri, type: "audio/mp4" };
        const body = await (await fetch(uri)).blob();
        return { uri: "", type: (body.type || "audio/webm").split(";")[0], body };
      },
      drop: async () => {
        await recorder.stop();
        if (Platform.OS !== "web") await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true });
      },
    };
  }, []);
}

/** One player for the bar, made when first needed and released with the screen. */
function useSpeaker(): Speaker {
  const player = useRef<AudioPlayer | null>(null);
  const ending = useRef<(() => void) | null>(null);
  const release = useRef<() => void>(() => {});
  useEffect(
    () => () => {
      ending.current?.();
      release.current();
      player.current?.remove();
      player.current = null;
    },
    [],
  );
  return useMemo<Speaker>(
    () => ({
      play: async (source: MediaSource) => {
        let address = source;
        release.current();
        release.current = () => {};
        if (FETCH_SOUND && source.headers) {
          // The web's player sends no headers: the sound is fetched first.
          const answer = await fetch(source.uri, { headers: source.headers, redirect: "error" });
          if (!answer.ok) throw new Error(String(answer.status));
          const kept = await keep(await answer.blob());
          release.current = kept.release;
          address = { uri: kept.uri };
        }
        await setAudioModeAsync({ playsInSilentMode: true }).catch(() => {});
        const one = player.current ?? (player.current = createAudioPlayer(null));
        await new Promise<void>((resolve, reject) => {
          let done = false;
          const end = (failed: boolean) => {
            if (done) return;
            done = true;
            listener.remove();
            clearInterval(watch);
            ending.current = null;
            if (failed) reject(new Error("not played"));
            else resolve();
          };
          one.replace(address);
          const listener = one.addListener("playbackStatusUpdate", (status) => {
            if (status.didJustFinish) end(false);
            else if ((status as { error?: unknown }).error && !status.isLoaded) end(true);
          });
          // The web's player says nothing when a sound ends on its own (its `ended` emits no
          // status): its state is read too, four times a second. A part never begun is a failure.
          const asked = Date.now();
          let started = false;
          const watch = setInterval(() => {
            const now = one.currentStatus;
            if (now?.playing || (now?.currentTime ?? 0) > 0) started = true;
            if (!started && Date.now() - asked > NEVER_STARTED_MS) return end(true);
            if (!now) return;
            if (now.didJustFinish || (now.isLoaded && now.duration > 0 && !now.playing && now.currentTime >= now.duration - 0.05)) end(false);
          }, 250);
          ending.current = () => end(false);
          one.play();
        });
      },
      stop: () => {
        player.current?.pause();
        ending.current?.();
      },
    }),
    [],
  );
}

export type Voice = {
  state: VoiceState;
  loop: VoiceLoop;
  check: boolean;
  setCheck: (on: boolean) => void;
  /** The words of the bar, as given. */
  texts: VoiceTexts;
  options: VoiceOptions;
};

export type UseVoiceProps = {
  api: VoiceApi;
  options: VoiceOptions;
  texts: VoiceTexts;
  /** The owner's: it sends the words and calls `voice.loop.answer` as the reply comes. */
  send: (text: string, meta: SendMeta) => Promise<void>;
  /** Tells a screen reader. */
  announce: (text: string) => void;
  /** "Check before sending" as the person last chose it here, if they did; and where it is kept. */
  readCheck?: () => Promise<boolean | null | undefined> | boolean | null | undefined;
  keepCheck?: (on: boolean) => Promise<void> | void;
  /** What hears a turn, in the place of the microphone's whole clip sent to `api.hear`. */
  ear?: Ear;
  /** Over an ear's line (`Ear.voice`): what speaking over this answer does, the echo check's
   * result, and stopping an answer still being written when it is spoken over (`LoopDeps`). */
  barge?: () => BargeMode;
  echoed?: (echoed: boolean) => void;
  cancel?: () => void;
};

/** Voice mode for a screen. The loop is made once, with the screen; what is given is read when used. */
export function useVoice({ api, options: given, texts, send, announce, readCheck, keepCheck, ear, barge, echoed, cancel }: UseVoiceProps): Voice {
  const mic = useMic();
  const speaker = useSpeaker();
  const [state, setState] = useState<VoiceState>(VOICE_OFF);
  const [check, setCheckState] = useState(given.checkByDefault);
  const checkNow = useRef(check);
  const touched = useRef(false);
  checkNow.current = check;
  const now = useRef({ api, given, texts, send, announce, readCheck, keepCheck, ear, barge, echoed, cancel });
  now.current = { api, given, texts, send, announce, readCheck, keepCheck, ear, barge, echoed, cancel };

  useEffect(() => {
    let live = true;
    Promise.resolve()
      .then(() => now.current.readCheck?.())
      .then((kept) => {
        // A choice made meanwhile wins over the one read.
        if (live && !touched.current && typeof kept === "boolean") setCheckState(kept);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  const setCheck = useCallback((on: boolean) => {
    touched.current = true;
    setCheckState(on);
    Promise.resolve()
      .then(() => now.current.keepCheck?.(on))
      .catch(() => {});
  }, []);

  const loop = useMemo(() => {
    const fromClip = clipEar(mic, (clip) => now.current.api.hear(clip));
    const heard: Ear = {
      start: () => (now.current.ear ?? fromClip).start(),
      level: () => (now.current.ear ?? fromClip).level(),
      end: () => (now.current.ear ?? fromClip).end(),
      drop: () => (now.current.ear ?? fromClip).drop(),
      get voice() {
        return now.current.ear?.voice;
      },
      ended: (listener) => {
        const ended = now.current.ear?.ended;
        return ended ? ended(listener) : () => {};
      },
    };
    return new VoiceLoop({
      ear: heard,
      speaker,
      api: { parts: (text) => now.current.api.parts(text), source: (id) => now.current.api.source(id), warm: () => now.current.api.warm?.() },
      get options() {
        return now.current.given;
      },
      get texts() {
        return now.current.texts;
      },
      bargeByVoice: BARGE_BY_VOICE,
      check: () => checkNow.current,
      send: (text, meta) => now.current.send(text, meta),
      onState: setState,
      announce: (text) => now.current.announce(text),
      soundTurn,
      barge: () => now.current.barge?.() ?? "off",
      echoed: (heard) => now.current.echoed?.(heard),
      cancel: () => now.current.cancel?.(),
    });
  }, [mic, speaker]);

  // Leaving the screen or the app going to the background stops the microphone and the voice.
  useEffect(() => {
    const watch = AppState.addEventListener("change", (state) => {
      // Not when it is only the phone's permission request in front (Android).
      if (state !== "active" && !askingForMicrophone()) loop.pause("left");
    });
    return () => {
      watch.remove();
      loop.off();
    };
  }, [loop]);

  return { state, loop, check, setCheck, texts, options: given };
}
