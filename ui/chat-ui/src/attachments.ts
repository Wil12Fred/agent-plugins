/* The files that will go with the next message. Each is sent to the server as soon as it is chosen,
 * so Send has nothing left to wait for; what is taken off is deleted there too.
 *
 * The one part of this package that uses the phone's own modules (its pickers and its microphone),
 * which both apps carry; it is imported by its path, so the rest loads without them. */

import { RecordingPresets, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder } from "expo-audio";
import { useCallback, useEffect, useRef, useState } from "react";
import { Platform } from "react-native";

import { type Attached, type ComposerAction, type Recording } from "./Composer";
import { canPhotograph, pickFiles, pickMedia, takePhoto } from "./pick";
import { MOST_FILES, noteOf, type FileDoor, type KeptFile, type LocalFile } from "./upload";

type Item = Attached & { kept?: KeptFile; abort?: () => void; /** What was chosen: sent again by `retry`. */ file?: LocalFile };

/** Those the server has and no message took, by what they are for. In memory only. */
const left = new Map<string, Item[]>();
let made = 0;

/** One after the other: on an Android phone, of two photos chosen together and sent at once the
 * first failed before the server heard of it, and the second went (seen on 2026-12-24, three times;
 * sent alone, the same photo went). The server takes them in turn anyway. */
let line: Promise<unknown> = Promise.resolve();
function inTurn(start: () => { result: Promise<KeptFile>; abort: () => void }): { result: Promise<KeptFile>; abort: () => void } {
  let now: { abort: () => void } | null = null;
  let dropped = false;
  const result = line.then(() => {
    if (dropped) throw { message: "Not sent." };
    const started = start();
    now = started;
    return started.result;
  });
  line = result.catch(() => undefined);
  return {
    result,
    abort: () => {
      dropped = true;
      now?.abort();
    },
  };
}

export function attachmentsLeft(keepAs: string): number {
  return left.get(keepAs)?.length ?? 0;
}

export function forgetAttachments(keepAs?: string): void {
  if (keepAs === undefined) left.clear();
  else left.delete(keepAs);
}

/** With `keepAs` (a conversation's id) what is ready is still there when its screen is opened
 * again; what was on its way is not. */
export function useAttachments(door: FileDoor, keepAs = "") {
  const [items, setItems] = useState<Item[]>(() => left.get(keepAs) ?? []);
  const [problem, setProblem] = useState("");
  const [seconds, setSeconds] = useState<number | null>(null);
  /** The voice note to be sent as soon as the server has it. */
  const [direct, setDirect] = useState("");
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const doorNow = useRef(door);
  doorNow.current = door;
  const alive = useRef(true);
  const all = useRef<Item[]>([]);
  all.current = items;

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      for (const one of all.current) one.abort?.();
    };
  }, []);

  useEffect(() => {
    if (!keepAs) return;
    const ready = items.filter((one) => one.state === "ready");
    if (ready.length) left.set(keepAs, ready);
    else left.delete(keepAs);
  }, [items, keepAs]);

  useEffect(() => {
    if (seconds === null) return undefined;
    const timer = setInterval(() => setSeconds((now) => (now === null ? null : now + 1)), 1000);
    return () => clearInterval(timer);
  }, [seconds === null]);

  const add = useCallback(
    (files: LocalFile[], straight = false) => {
      const room = MOST_FILES - all.current.length;
      setProblem(files.length > room ? `At most ${MOST_FILES} files go with a message.` : "");
      for (const file of files.slice(0, room)) {
        const key = `file-${(made += 1)}`;
        setItems((now) => [...now, { key, name: file.name, note: "Sending…", state: "sending", file }]);
        if (straight) setDirect(key);
        send(key, file);
      }
    },
    [],
  );

  /** Sent in its turn; how it went is told on its chip. */
  const send = useCallback((key: string, file: LocalFile) => {
    const { result, abort } = inTurn(() => doorNow.current.upload(file));
    const change = (next: Partial<Item>) => {
      if (alive.current) setItems((now) => now.map((one) => (one.key === key ? { ...one, ...next } : one)));
    };
    change({ state: "sending", note: "Sending…", abort });
    result.then(
      (kept) => change({ state: "ready", note: noteOf(kept), kept, abort: undefined }),
      (error) => change({ state: "failed", note: (error as { message?: string }).message || "The file could not be sent.", abort: undefined }),
    );
  }, []);

  const choose = (pick: () => Promise<LocalFile[]>) => () => {
    setProblem("");
    pick().then((files) => add(files), (error) => setProblem((error as { message?: string }).message || "It could not be opened."));
  };

  async function startRecording() {
    setProblem("");
    try {
      if (!(await requestRecordingPermissionsAsync()).granted) return setProblem("The microphone is not allowed for this app.");
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      recorder.record();
      setSeconds(0);
    } catch (error) {
      setProblem((error as { message?: string }).message || "It could not record.");
    }
  }

  /** `send`: it goes as soon as the server has it. `keep`: it waits with the message being written. */
  async function endRecording(then: "send" | "keep" | "drop") {
    setSeconds(null);
    try {
      await recorder.stop();
      await setAudioModeAsync({ allowsRecording: false });
      const uri = recorder.uri;
      if (then === "drop" || !uri) return;
      const stamp = new Date().toTimeString().slice(0, 5).replace(":", "");
      if (Platform.OS !== "web") return add([{ uri, name: `voice-${stamp}.m4a`, type: "audio/mp4" }], then === "send");
      const body = await (await fetch(uri)).blob();
      add([{ uri: "", name: `voice-${stamp}.webm`, type: body.type || "audio/webm", body }], then === "send");
    } catch (error) {
      setProblem((error as { message?: string }).message || "The recording was lost.");
    }
  }

  const actions: ComposerAction[] = [
    ...(canPhotograph ? [{ label: "Camera", icon: "camera" as const, onPress: choose(takePhoto) }] : []),
    { label: "Photo or video", icon: "photo", onPress: choose(() => pickMedia(Math.max(1, MOST_FILES - items.length))) },
    { label: "File", icon: "file", onPress: choose(pickFiles) },
  ];
  const recording: Recording | null = seconds === null ? null : { seconds, onStop: () => void endRecording("keep"), onSend: () => void endRecording("send"), onCancel: () => void endRecording("drop") };

  return {
    /** A voice note was sent off and the server has it, and nothing else is on its way: send now. */
    due: direct !== "" && items.some((one) => one.key === direct && one.state === "ready") && items.every((one) => one.state !== "sending"),
    record: () => void startRecording(),
    attached: items as Attached[],
    actions,
    recording,
    problem,
    kept: items.flatMap((one) => (one.kept ? [one.kept] : [])),
    ids: items.flatMap((one) => (one.kept ? [one.kept.id] : [])),
    names: items.flatMap((one) => (one.kept ? [one.kept.name] : [])),
    /** One that failed, sent again as it was chosen. */
    retry: (key: string) => {
      const failed = items.find((one) => one.key === key && one.state === "failed" && one.file);
      if (failed?.file) send(key, failed.file);
    },
    remove: (key: string) => {
      const gone = items.find((one) => one.key === key);
      gone?.abort?.();
      if (gone?.kept) doorNow.current.drop(gone.kept.id).catch(() => {});
      setItems((now) => now.filter((one) => one.key !== key));
      if (key === direct) setDirect("");
    },
    /** They went with a message: the server keeps them, this list starts again. `restore` undoes it
     * when the message did not go. */
    take: () => {
      const taken = items;
      setItems([]);
      setDirect("");
      return () => {
        // The message failed after its screen was left: they wait there for whoever comes back.
        if (!alive.current && keepAs) left.set(keepAs, [...taken.filter((one) => one.state === "ready"), ...(left.get(keepAs) ?? [])]);
        setItems((now) => [...taken, ...now]);
      };
    },
  };
}

/** Send a voice note once the server has it, with what was written meanwhile. */
export function useSendWhenDue(due: boolean, send: () => unknown): void {
  const latest = useRef(send);
  latest.current = send;
  useEffect(() => {
    if (due) void latest.current();
  }, [due]);
}
