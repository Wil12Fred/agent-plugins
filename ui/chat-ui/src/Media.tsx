/* The pictures and recordings of an answer. Nothing is fetched from an address the app did not
 * accept (`ChatMedia`): what it refuses is told by its alt. The place a picture takes is known
 * before it loads, so that the chat does not jump; a recording loads when it is first played. */

import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from "expo-audio";
import { useEventListener } from "expo";
import { Image } from "expo-image";
import { type ComponentRef, createContext, memo, useContext, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { ActivityIndicator, Modal, Platform, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { useFetched } from "./fetched";
import { Icon } from "./Icon";
import { clock, frameOf, grownWidth, oneAtATime, wholeSizes, type Media, type MediaSource, type ResolveMedia } from "./media-types";
import { SPACE, useChatColors, useChatStyles, type ChatColors } from "./theme";

const Resolve = createContext<ResolveMedia>(() => null);
const FontScale = createContext<number | undefined>(undefined);

/** Once, at the app's root. `resolve` must be the same function from one render to the next.
 * `fontScale`: the scale the app's text is drawn at, when it knows it better than the window does
 * (Android reports a change made while the app runs only when it comes back to the front). */
export function ChatMedia({ resolve, fontScale, children }: { resolve: ResolveMedia; fontScale?: number; children: ReactNode }) {
  return (
    <Resolve.Provider value={resolve}>
      <FontScale.Provider value={fontScale}>{children}</FontScale.Provider>
    </Resolve.Provider>
  );
}

/** The font scale pictures grow by (STUDY-0208): the app's, else the window's. */
function useFontScale(): number {
  const given = useContext(FontScale);
  const { fontScale } = useWindowDimensions();
  return given ?? (fontScale || 1);
}

export function MediaList({ media, under }: { media: Media[]; under: boolean }) {
  const styles = useChatStyles(makeStyles);
  if (!media.length) return null;
  return (
    <View style={[styles.list, under && styles.under]}>
      {media.map((one, i) => (
        <MediaItem key={`${i}-${one.url}`} media={one} />
      ))}
    </View>
  );
}

export const MediaItem = memo(function MediaItem({ media }: { media: Media }) {
  const styles = useChatStyles(makeStyles);
  const resolve = useContext(Resolve);
  const source = useMemo(() => resolve(media.url), [resolve, media.url]);
  const name = media.alt || (media.kind === "image" ? "no description" : "recording");
  if (!source) return <Text style={styles.muted} selectable>{`${media.kind === "image" ? "Image" : "Audio"} not shown: ${name}`}</Text>;
  return (
    <View style={styles.item}>
      {media.kind === "image" ? <Picture media={media} name={name} source={source} /> : <Sound media={media} name={name} source={source} />}
      {media.credit ? (
        <Text style={styles.credit} selectable>
          {media.credit}
        </Text>
      ) : null}
    </View>
  );
});

function Picture({ media, name, source }: { media: Media; name: string; source: MediaSource }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<"loading" | "shown" | "failed">("loading");
  const [whole, setWhole] = useState(false);
  const [tall, setTall] = useState(0);
  const [found, setFound] = useState(0);
  const fetched = useFetched(source, "image", attempt);
  const frame = frameOf(media);
  const fontScale = useFontScale();
  const [place, setPlace] = useState(0);
  // Above 1.0 the picture is wider than its place, and scrolls across inside it (STUDY-0208).
  const grown = grownWidth(place, fontScale);
  const failed = fetched.failed || state === "failed";
  const shown = state === "shown" && !failed;
  const press = () => {
    if (shown) return setWhole(true);
    if (!failed) return;
    setState("loading");
    setAttempt(attempt + 1);
  };
  const button = (
      // One button through every state: whoever pressed it with a keyboard stays on it.
      <Pressable
        // Failed, it is as tall as the picture's place was; taller only if its words need it.
        style={[styles.frame, Platform.OS === "web" && styles.ring, failed ? { minHeight: tall } : { aspectRatio: frame.aspectRatio }, grown && !failed ? { width: grown } : null, !shown && styles.box]}
        onLayout={(event) => !failed && setTall(event.nativeEvent.layout.height)}
        onPress={press}
        accessibilityRole="button"
        accessibilityState={{ busy: !shown && !failed }}
        accessibilityLabel={failed ? `${name}. The image could not be loaded. Retry` : `Image: ${name}${shown ? "" : ", loading"}`}
        accessibilityHint={shown ? "Opens it on the whole screen" : undefined}
        accessibilityLiveRegion={failed ? "polite" : "none"}
      >
        {failed ? (
          <View style={styles.failed}>
            <Text style={styles.text}>{name}</Text>
            <Text style={styles.danger}>The image could not be loaded.</Text>
            <Text style={styles.retry}>Retry</Text>
          </View>
        ) : fetched.source ? (
          <Image
            key={attempt}
            source={fetched.source}
            style={StyleSheet.absoluteFill}
            contentFit="contain"
            cachePolicy="memory"
            accessible={false}
            alt=""
            // The web drops an empty alt; the button around it already says what it shows.
            {...(Platform.OS === "web" ? { "aria-hidden": true } : null)}
            onLoad={(event) => {
              setFound(event.source.height > 0 ? event.source.width / event.source.height : 0);
              setState("shown");
            }}
            onError={() => setState("failed")}
          />
        ) : null}
        {shown || failed ? null : <ActivityIndicator color={colors.muted} />}
      </Pressable>
  );
  return (
    // Its greatest width is set out here: beside the proportions, Android reckons the height without it.
    <View style={{ maxWidth: frame.maxWidth }} onLayout={(event) => setPlace(event.nativeEvent.layout.width)}>
      {grown && !failed ? (
        // The frame holds the button, never the other way round; it is no stop of its own: the
        // enlarged view shows all of it. It starts at the left edge, where the y axis is.
        <ScrollView horizontal style={styles.scroller} focusable={false} accessible={false}>
          {button}
        </ScrollView>
      ) : (
        button
      )}
      {/* Its line is there from the start, so that nothing moves when the picture arrives. */}
      <Text style={[styles.hint, !shown && styles.hidden]} onPress={shown ? press : undefined} accessible={false} importantForAccessibility="no" aria-hidden>
        {grown && !failed ? "Scroll across · Tap to enlarge" : "Tap to enlarge"}
      </Text>
      {whole && shown && fetched.source ? <Whole name={name} credit={media.credit} source={fetched.source} ratio={media.width && media.height ? media.width / media.height : found} fontScale={fontScale} onClose={() => setWhole(false)} /> : null}
    </View>
  );
}

/** A picture on the whole screen; larger, it is moved with the finger. It is the one already in
 * memory: nothing is asked of the server. */
function Whole({ name, credit, source, ratio, fontScale, onClose }: { name: string; credit?: string; source: MediaSource; ratio: number; fontScale: number; onClose: () => void }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  const window = useWindowDimensions();
  // Null in an app without the provider; then the status bar's usual height is kept free.
  const insets = useContext(SafeAreaInsetsContext) ?? { top: Platform.OS === "web" ? 0 : 48, bottom: Platform.OS === "web" ? 0 : 32, left: 0, right: 0 };
  const [large, setLarge] = useState(false);
  const [room, setRoom] = useState({ width: window.width, height: window.height - 160 });
  const across = useRef<ComponentRef<typeof ScrollView>>(null);
  const down = useRef<ComponentRef<typeof ScrollView>>(null);
  // The picture's own size in the room there is, so that no empty margin is scrolled over.
  const width = ratio ? Math.min(room.width, room.height * ratio) : room.width;
  const height = ratio ? width / ratio : room.height;
  // It opens no smaller than the picture was in the chat, and "Larger" is larger than that.
  const sizes = wholeSizes(fontScale);
  const times = large ? sizes.larger : sizes.open;
  // What was in the middle stays there.
  useEffect(() => {
    if (times <= 1) return undefined;
    const frame = requestAnimationFrame(() => {
      across.current?.scrollTo({ x: Math.max(0, (width * times - room.width) / 2), animated: false });
      down.current?.scrollTo({ y: Math.max(0, (height * times - room.height) / 2), animated: false });
    });
    return () => cancelAnimationFrame(frame);
  }, [times, width, height, room.width, room.height]);
  return (
    <Modal visible animationType="none" onRequestClose={onClose} statusBarTranslucent navigationBarTranslucent aria-label={`Image: ${name}`}>
      <View style={[styles.whole, { paddingTop: insets.top, paddingBottom: insets.bottom, paddingLeft: insets.left, paddingRight: insets.right }]} accessibilityViewIsModal>
        <View style={styles.bar}>
          <Pressable style={styles.button} onPress={() => setLarge(!large)} accessibilityRole="button">
            <Text style={styles.buttonText}>{large ? (sizes.open > 1 ? "Smaller" : "Whole") : "Larger"}</Text>
          </Pressable>
          {/* Close at the trailing end, as every sheet and dialog of both apps has it (ui/DESIGN.md). */}
          <Pressable style={[styles.button, styles.withIcon]} onPress={onClose} accessibilityRole="button" accessibilityLabel="Close the image">
            <Icon name="close" size={20} color={colors.accent} />
            <Text style={styles.buttonText}>Close</Text>
          </Pressable>
        </View>
        <View style={styles.room} onLayout={(event) => setRoom({ width: event.nativeEvent.layout.width, height: event.nativeEvent.layout.height })}>
          <ScrollView ref={down} contentContainerStyle={styles.middle}>
            {/* As wide as the room and no wider: otherwise it has nothing to scroll. */}
            <ScrollView
              ref={across}
              horizontal
              style={{ width: room.width }}
              contentContainerStyle={styles.middle}
              // A keyboard stop only when there is something to scroll across, and named.
              focusable={Platform.OS === "web" && width * times > room.width + 1}
              {...(Platform.OS === "web" ? { role: "region", "aria-label": `${name}, scroll across` } : null)}
            >
              <Image source={source} style={{ width: width * times, height: height * times }} contentFit="contain" cachePolicy="memory" accessible accessibilityLabel={name} alt={name} {...(Platform.OS === "web" ? { "aria-label": name } : null)} />
            </ScrollView>
          </ScrollView>
        </View>
        {credit ? <Text style={[styles.credit, styles.foot]}>{credit}</Text> : null}
      </View>
    </Modal>
  );
}

const playing = oneAtATime();

/** Stops the recording that plays, or the one about to: for an app that leaves the chat, or opens
 * something with a sound of its own over it. It keeps its place. */
export function stopSound(): void {
  playing.stop();
}

/** For another sound of the chat's, such as an answer read aloud: it silences the one that plays,
 * and is silenced by the next. */
export const soundTurn = { start: (stop: () => void) => playing.start(stop), end: (stop: () => void) => playing.end(stop) };

type Sounding = { state: "idle" | "loading" | "playing" | "paused" | "failed"; at: number; length: number };
type Controls = { toggle: () => void; restart: () => void; pause: () => void };

/** A recording. Nothing is asked of the server until it is played. The row is one and the same
 * through every state, so that a keyboard or a screen reader is not thrown off the button. */
function Sound({ media, name, source }: { media: Media; name: string; source: MediaSource }) {
  const styles = useChatStyles(makeStyles);
  const colors = useChatColors();
  const [attempt, setAttempt] = useState(0);
  const [now, setNow] = useState<Sounding>({ state: "idle", at: 0, length: 0 });
  const controls = useRef<Controls | null>(null);
  const { state, at } = now;
  const length = now.length || media.seconds || 0;
  const total = clock(length || undefined);
  const begun = state === "playing" || state === "paused";
  const loading = useRef(false);
  loading.current = state === "loading";
  const [halt] = useState(() => () => {
    if (!loading.current) return controls.current?.pause();
    setAttempt(0);
    setNow((was) => ({ ...was, state: "idle" }));
  });
  useEffect(() => () => playing.end(halt), [halt]);
  const [shownWords, setShownWords] = useState(false);
  const press = () => {
    if (begun) return controls.current?.toggle();
    if (state === "loading") return;
    // From the press on, and not from the first sound: one still loading is stopped too.
    playing.start(halt);
    setNow({ ...now, state: "loading" });
    setAttempt(attempt + 1);
  };
  // What was heard is kept: Retry goes on from there.
  const [fail] = useState(() => () => setNow((was) => ({ ...was, state: "failed" })));
  const word = { idle: "Play", loading: "Loading", playing: "Pause", paused: "Play", failed: "Retry" }[state];
  return (
    <View style={[styles.box, styles.sound]}>
      <View style={styles.row}>
        {attempt > 0 && state !== "failed" ? <Fetching key={attempt} source={source} attempt={attempt} from={at} controls={controls} onPlay={() => playing.start(halt)} onChange={setNow} onFail={fail} /> : null}
        <Pressable style={styles.play} onPress={press} accessibilityRole="button" accessibilityState={{ busy: state === "loading" }} accessibilityLabel={`${word}: ${name}${total ? `, ${total}` : ""}`}>
          {state === "loading" ? <ActivityIndicator color={colors.onAccent} /> : <Text style={styles.playText}>{state === "playing" ? "❚❚" : "▶\uFE0E"}</Text>}
        </Pressable>
        <View style={styles.rest}>
          <Text style={styles.text}>{name}</Text>
          {state === "failed" ? (
            <>
              <Text style={styles.danger} accessibilityLiveRegion="polite">
                {at > 0.05 ? `The recording stopped loading at ${clock(at)}.` : "The recording could not be loaded."}
              </Text>
              <Text style={styles.retry} onPress={press} accessible={false} aria-hidden>
                Retry
              </Text>
            </>
          ) : (
            <>
              <View style={styles.track} accessibilityElementsHidden importantForAccessibility="no-hide-descendants" aria-hidden>
                <View style={[styles.done, { width: `${length ? Math.min(100, (at / length) * 100) : 0}%` }]} />
              </View>
              <Text style={styles.muted}>{at > 0.05 ? [clock(at), total].filter(Boolean).join(" / ") : total}</Text>
            </>
          )}
        </View>
        {begun ? (
          <Pressable style={styles.again} onPress={() => controls.current?.restart()} accessibilityRole="button" accessibilityLabel={`From the start: ${name}`}>
            <Text style={styles.buttonText}>↺</Text>
          </Pressable>
        ) : state === "failed" ? null : (
          // Its place is kept, so that the words do not move when it appears.
          <View style={styles.again} />
        )}
      </View>
      {media.words ? (
        <>
          <Pressable style={styles.wordsButton} onPress={() => setShownWords(!shownWords)} accessibilityRole="button" accessibilityState={{ expanded: shownWords }} accessibilityLabel={`${shownWords ? "Hide" : "Show"} the words: ${name}`}>
            <Text style={styles.buttonText}>{shownWords ? "Hide the words" : "Show the words"}</Text>
          </Pressable>
          {shownWords ? (
            <Text style={[styles.text, styles.words]} selectable>
              {media.words}
            </Text>
          ) : null}
        </>
      ) : null}
    </View>
  );
}

/** `from`: where it goes on, after a failure half way. */
type PartProps = { from: number; controls: RefObject<Controls | null>; onPlay: () => void; onChange: (now: Sounding) => void; onFail: () => void };

function Fetching({ source, attempt, ...rest }: { source: MediaSource; attempt: number } & PartProps) {
  const fetched = useFetched(source, "audio", attempt);
  const { onFail } = rest;
  useEffect(() => {
    if (fetched.failed) onFail();
  }, [fetched.failed, onFail]);
  // No player before there is something to play: a browser's says that nothing at all is loaded.
  return fetched.source ? <Engine source={fetched.source} {...rest} /> : null;
}

/** The player itself; it draws nothing. */
function Engine({ source, from, controls, onPlay, onChange, onFail }: { source: MediaSource } & PartProps) {
  const player = useAudioPlayer(source);
  const status = useAudioPlayerStatus(player);
  /** It was loaded once: from then on a wait for more of it is not "loading". */
  const [loaded, setLoaded] = useState(false);

  const play = () => {
    onPlay();
    // Heard with the phone on silent too: somebody pressed Play.
    void setAudioModeAsync({ playsInSilentMode: true }).catch(() => {});
    player.play();
  };
  // Heard as it is said: the player tells an error once, its next status has forgotten it, and the
  // last status is all a render sees. A browser that refuses to start by itself has the recording
  // loaded: that is a pause, not a failure.
  useEventListener(player, "playbackStatusUpdate", (said) => {
    if (said.error && !said.isLoaded) onFail();
  });
  useEffect(() => {
    if (!status.isLoaded || loaded) return;
    setLoaded(true);
    if (from > 0.05) void player.seekTo(from).then(play, play);
    else play();
  });
  useEffect(() => {
    if (loaded) onChange({ state: status.playing ? "playing" : "paused", at: status.currentTime, length: status.duration });
  }, [loaded, status.playing, status.currentTime, status.duration, onChange]);
  useEffect(() => {
    controls.current = {
      toggle: () => (player.playing ? player.pause() : play()),
      restart: () => void player.seekTo(0),
      pause: () => player.pause(),
    };
  });
  useEffect(
    () => () => {
      controls.current = null;
    },
    [controls],
  );
  useEffect(() => {
    if (!status.didJustFinish) return;
    player.pause();
    void player.seekTo(0);
  }, [status.didJustFinish, player]);
  return null;
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    list: { gap: 12 },
    under: { marginTop: 10 },
    item: { gap: 4 },
    scroller: { width: "100%", borderRadius: 8 },
    // On the web the focus ring is drawn inside: a frame that scrolls across clips what is outside it.
    ring: { outlineOffset: -3 } as object,
    frame: { width: "100%", justifyContent: "center", alignItems: "center", overflow: "hidden", borderRadius: 8 },
    // Only while there is no picture: one that paints its own card gets no other behind it.
    box: { backgroundColor: c.sunken, borderColor: c.border, borderWidth: 1, borderRadius: 8 },
    failed: { padding: 12, gap: 6, alignItems: "flex-start", alignSelf: "stretch" },
    text: { color: c.text, fontSize: 15, lineHeight: 21 },
    muted: { color: c.muted, fontSize: 14 },
    credit: { color: c.muted, fontSize: 12 },
    danger: { color: c.danger, fontSize: 14 },
    button: { minHeight: 48, minWidth: 48, paddingHorizontal: 12, justifyContent: "center", alignItems: "center" },
    hint: { color: c.muted, fontSize: 12, marginTop: 4 },
    hidden: { opacity: 0 },
    wordsButton: { minHeight: 48, paddingHorizontal: 12, justifyContent: "center", alignSelf: "flex-start" },
    words: { paddingHorizontal: 12, paddingBottom: 12 },
    retry: { color: c.accent, fontSize: 16, fontWeight: "600", paddingVertical: 6 },
    buttonText: { color: c.accent, fontSize: 16, fontWeight: "600" },
    whole: { flex: 1, backgroundColor: c.card },
    bar: { flexDirection: "row", justifyContent: "space-between", padding: 8 },
    withIcon: { flexDirection: "row", gap: SPACE.s },
    room: { flex: 1 },
    foot: { paddingHorizontal: 12, paddingVertical: 8 },
    middle: { flexGrow: 1, justifyContent: "center", alignItems: "center" },
    sound: { maxWidth: 560 },
    row: { flexDirection: "row", alignItems: "center", gap: 10, padding: 10 },
    play: { width: 48, height: 48, borderRadius: 24, backgroundColor: c.accent, justifyContent: "center", alignItems: "center" },
    playText: { color: c.onAccent, fontSize: 18 },
    rest: { flex: 1, gap: 4 },
    track: { height: 4, borderRadius: 2, backgroundColor: c.border, overflow: "hidden" },
    done: { height: 4, backgroundColor: c.accent },
    again: { width: 48, height: 48, justifyContent: "center", alignItems: "center" },
  });
