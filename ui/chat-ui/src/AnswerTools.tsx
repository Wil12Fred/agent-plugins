/* Under an answer: copy its words, and hear them. Heard, it is read part by part, each made by the
 * server's voice when it is asked for: the first is heard while the next is made, and the one after
 * is asked for ahead. One sound of the chat at a time: this one silences a recording, and the next
 * silences it. */

import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from "expo-audio";
import { useEventListener } from "expo";
import * as Clipboard from "expo-clipboard";
import { useCallback, useEffect, useRef, useState } from "react";
import { AccessibilityInfo, ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";

import { useFetched } from "./fetched";
import { Icon } from "./Icon";
import { soundTurn } from "./Media";
import { type MediaSource } from "./media-types";
import { useChatColors, useChatStyles, type ChatColors } from "./theme";

/** How an answer is heard: the parts the server reads it in, and where each one's sound is. */
export type Listening = {
  parts: (text: string) => Promise<{ id: string }[]>;
  source: (id: string) => MediaSource;
};

type Heard = { state: "idle" } | { state: "loading" | "playing"; ids: string[]; at: number } | { state: "failed"; why: string };

const COPIED_MS = 2000;

export function AnswerTools({ text, listen }: { text: string; listen?: Listening }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  const [copied, setCopied] = useState(false);
  const [heard, setHeard] = useState<Heard>({ state: "idle" });
  const asked = useRef(0);

  useEffect(() => {
    if (!copied) return undefined;
    const timer = setTimeout(() => setCopied(false), COPIED_MS);
    return () => clearTimeout(timer);
  }, [copied]);

  const copy = () => {
    void Clipboard.setStringAsync(text).then(
      () => {
        setCopied(true);
        AccessibilityInfo.announceForAccessibility("Copied");
      },
      () => setHeard({ state: "failed", why: "It could not be copied." }),
    );
  };

  const halt = useCallback(() => {
    asked.current += 1;
    setHeard({ state: "idle" });
  }, []);
  useEffect(() => () => soundTurn.end(halt), [halt]);

  const toggle = () => {
    if (!listen) return;
    if (heard.state === "loading" || heard.state === "playing") {
      soundTurn.end(halt);
      return halt();
    }
    const mine = ++asked.current;
    soundTurn.start(halt);
    setHeard({ state: "loading", ids: [], at: 0 });
    listen.parts(text).then(
      (parts) => {
        if (asked.current !== mine) return;
        if (!parts.length) return setHeard({ state: "failed", why: "There is nothing in it to read aloud." });
        setHeard({ state: "loading", ids: parts.map((one) => one.id), at: 0 });
      },
      (failed: { message?: string }) => {
        if (asked.current === mine) setHeard({ state: "failed", why: failed?.message || "It could not be read aloud." });
      },
    );
  };

  const next = useCallback(() => {
    setHeard((now) => {
      if (now.state !== "loading" && now.state !== "playing") return now;
      if (now.at + 1 >= now.ids.length) {
        soundTurn.end(halt);
        return { state: "idle" };
      }
      return { state: "loading", ids: now.ids, at: now.at + 1 };
    });
  }, [halt]);
  const started = useCallback(() => setHeard((now) => (now.state === "loading" ? { ...now, state: "playing" } : now)), []);
  const failed = useCallback(() => {
    soundTurn.end(halt);
    setHeard({ state: "failed", why: "The voice did not answer. Try again." });
  }, [halt]);

  const sounding = heard.state === "loading" || heard.state === "playing";
  const current = sounding && heard.ids.length ? heard.ids[heard.at] : "";
  const ahead = sounding && heard.at + 1 < heard.ids.length ? heard.ids[heard.at + 1] : "";

  return (
    <View>
      <View style={styles.row}>
        <Pressable style={styles.button} onPress={copy} accessibilityRole="button" accessibilityLabel={copied ? "Copied" : "Copy the answer"} hitSlop={4}>
          <Icon name={copied ? "copied" : "copy"} size={20} color={colors.muted} />
        </Pressable>
        {listen ? (
          <Pressable style={styles.button} onPress={toggle} accessibilityRole="button" accessibilityLabel={sounding ? "Stop reading aloud" : "Read the answer aloud"} accessibilityState={{ busy: heard.state === "loading" }} hitSlop={4}>
            {heard.state === "loading" ? <ActivityIndicator size="small" color={colors.muted} /> : <Icon name={sounding ? "stop" : "play"} size={20} color={colors.muted} />}
          </Pressable>
        ) : null}
      </View>
      {heard.state === "failed" ? (
        <Text style={styles.why} accessibilityLiveRegion="polite">
          {heard.why}
        </Text>
      ) : null}
      {listen && current ? <Part key={current} source={listen.source(current)} onStart={started} onEnd={next} onFail={failed} /> : null}
      {listen && ahead ? <Ahead source={listen.source(ahead)} /> : null}
    </View>
  );
}

/** A part: fetched first on the web, where the player sends no headers. */
function Part({ source, ...rest }: { source: MediaSource; onStart: () => void; onEnd: () => void; onFail: () => void }) {
  const fetched = useFetched(source, "audio", 0);
  const { onFail } = rest;
  useEffect(() => {
    if (fetched.failed) onFail();
  }, [fetched.failed, onFail]);
  return fetched.source ? <Player source={fetched.source} {...rest} /> : null;
}

function Player({ source, onStart, onEnd, onFail }: { source: MediaSource; onStart: () => void; onEnd: () => void; onFail: () => void }) {
  const player = useAudioPlayer(source);
  const status = useAudioPlayerStatus(player);
  const [begun, setBegun] = useState(false);
  useEventListener(player, "playbackStatusUpdate", (said) => {
    if (said.error && !said.isLoaded) onFail();
  });
  useEffect(() => {
    if (!status.isLoaded || begun) return;
    setBegun(true);
    void setAudioModeAsync({ playsInSilentMode: true }).catch(() => {});
    player.play();
    onStart();
  });
  useEffect(() => {
    if (status.didJustFinish) onEnd();
  }, [status.didJustFinish, onEnd]);
  useEffect(() => () => player.pause(), [player]);
  return null;
}

/** The next part, asked for while this one is heard: the server makes it now, and keeps it. */
function Ahead({ source }: { source: MediaSource }) {
  const { uri } = source;
  const headers = source.headers ? JSON.stringify(source.headers) : "";
  useEffect(() => {
    const gone = new AbortController();
    fetch(uri, { headers: headers ? (JSON.parse(headers) as Record<string, string>) : {}, signal: gone.signal }).then(
      (answer) => answer.arrayBuffer(),
      () => null,
    ).catch(() => null);
    return () => gone.abort();
  }, [uri, headers]);
  return null;
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    row: { flexDirection: "row", gap: 4, marginTop: 2, marginLeft: -12 },
    button: { minWidth: 44, minHeight: 44, justifyContent: "center", alignItems: "center" },
    why: { color: c.danger, fontSize: 13, marginTop: 2 },
  });
