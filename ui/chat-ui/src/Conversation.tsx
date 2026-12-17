/* A conversation on the whole screen: a head that stays, the messages, and what is written with,
 * always at the bottom and above the keyboard. Both apps' chats are this one. */

import { useCallback, useEffect, useRef, useState, type ReactElement, type ReactNode } from "react";
import { ActivityIndicator, FlatList, StyleSheet, Text, View, type GestureResponderEvent, type LayoutChangeEvent, type NativeScrollEvent, type NativeSyntheticEvent } from "react-native";
import { KeyboardAvoidingView } from "react-native-keyboard-controller";

import { useChatStyles, type ChatColors } from "./theme";

/** How long after opening, or after a new message, the list may still be laying itself out. */
const SETTLE_MS = 1000;
/** The room around the messages. */
const EDGE = 16;

/** Keeps a conversation at its last message: when it opens and when ``key`` changes (a new
 * message), for as long as it is still being laid out, and all along while ``follow`` (an answer
 * streams in).
 * A change of size at another time moves nothing: something was opened in order to be read.
 * Only while the reader is at the end: whoever scrolled up to read is not thrown back down. */
function useStickToEnd(key: string | number, follow: boolean, count: number, startOfLong: boolean) {
  const list = useRef<FlatList>(null);
  const settling = useRef(0);
  const atEnd = useRef(true);
  const last = useRef(0);
  // The scroll view's own end. The list's `scrollToEnd` adds up its rows, without the padding under
  // the last one: it stopped short, with the end of the last message behind the composer.
  const toEnd = useCallback(() => {
    requestAnimationFrame(() => (list.current?.getScrollResponder() as { scrollToEnd?: (how: { animated: boolean }) => void } | null | undefined)?.scrollToEnd?.({ animated: false }));
  }, []);
  /** A message has just been added to others, with the reader at the end: if it turns out taller
   * than the list, its beginning is shown. `at`: its place. */
  const arrived = useRef<{ at: number; until: number } | null>(null);
  const had = useRef(count);
  const room = useRef(0);
  useEffect(() => {
    const more = had.current > 0 && count > had.current;
    had.current = count;
    if (startOfLong && more && atEnd.current) arrived.current = { at: count - 1, until: Date.now() + SETTLE_MS };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [count]);
  const onLastLayout = useCallback((height: number) => {
    const one = arrived.current;
    if (!one || !room.current || height + EDGE <= room.current) return;
    arrived.current = null;
    if (Date.now() > one.until) return;
    settling.current = 0;
    atEnd.current = false;
    // After the list has measured it too, and after a move to the end already asked for.
    requestAnimationFrame(() => requestAnimationFrame(() => list.current?.scrollToIndex({ index: one.at, viewPosition: 0, viewOffset: EDGE, animated: false })));
  }, []);
  useEffect(() => {
    if (!atEnd.current) return;
    settling.current = Date.now() + SETTLE_MS;
    toEnd();
  }, [key, toEnd]);
  const onContentSizeChange = useCallback(() => {
    if ((follow && atEnd.current) || Date.now() < settling.current) toEnd();
  }, [follow, toEnd]);
  const onScroll = useCallback((event: NativeSyntheticEvent<NativeScrollEvent>) => {
    const { contentOffset, contentSize, layoutMeasurement } = event.nativeEvent;
    const near = contentSize.height - contentOffset.y - layoutMeasurement.height < 80;
    // An answer that grew faster than the list followed is not the reader going up: only a move
    // towards the start is.
    if (near) atEnd.current = true;
    else if (contentOffset.y < last.current - 2) atEnd.current = false;
    last.current = contentOffset.y;
  }, []);
  // The keyboard and a field of more lines take their height from the list: its end stays in view.
  const onLayout = useCallback((event: LayoutChangeEvent) => {
    room.current = event.nativeEvent.layout.height;
    if (atEnd.current) toEnd();
  }, [toEnd]);
  return { list, atEnd, toEnd, onContentSizeChange, onScroll, onLayout, onLastLayout };
}

/** Pulled this far up, in points, when the messages do not fill the screen. */
const PULL = 60;
/** A drag may begin this short of the end: a list that opened at its last message often is. */
const SHORT = 48;
/** The sign that it is looking stays this long at least: a flash says nothing. */
const SEEN_MS = 600;

/** Looking for more at the end: pulling up there, where no scroll is left. A list that scrolls
 * tells when a drag begins and ends, and one that began at the end and never left it was a pull; a
 * short one does not scroll, and there the finger itself is followed. */
function usePullAtEnd(onRefresh?: () => Promise<unknown> | void) {
  const [looking, setLooking] = useState(false);
  const busy = useRef(false);
  const drag = useRef<{ from: number; least: number } | null>(null);
  const finger = useRef<{ x: number; y: number } | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const look = async () => {
    if (!onRefresh || busy.current) return;
    busy.current = true;
    setLooking(true);
    try {
      await Promise.all([onRefresh(), new Promise((done) => setTimeout(done, SEEN_MS))]);
    } finally {
      busy.current = false;
      if (alive.current) setLooking(false);
    }
  };
  const left = ({ contentOffset, contentSize, layoutMeasurement }: NativeScrollEvent) => contentSize.height - contentOffset.y - layoutMeasurement.height;
  return {
    looking,
    moved: (event: NativeScrollEvent) => {
      if (drag.current) drag.current.least = Math.min(drag.current.least, event.contentOffset.y);
    },
    on: onRefresh
      ? {
          onScrollBeginDrag: ({ nativeEvent }: NativeSyntheticEvent<NativeScrollEvent>) => {
            finger.current = null;
            drag.current = left(nativeEvent) <= SHORT ? { from: nativeEvent.contentOffset.y, least: nativeEvent.contentOffset.y } : null;
          },
          onScrollEndDrag: ({ nativeEvent }: NativeSyntheticEvent<NativeScrollEvent>) => {
            const began = drag.current;
            drag.current = null;
            if (began && left(nativeEvent) <= 2 && began.least >= began.from - 2) void look();
          },
          onTouchStart: ({ nativeEvent }: GestureResponderEvent) => {
            finger.current = { x: nativeEvent.pageX, y: nativeEvent.pageY };
          },
          onTouchEnd: ({ nativeEvent }: GestureResponderEvent) => {
            const began = finger.current;
            finger.current = null;
            if (began && began.y - nativeEvent.pageY > PULL && Math.abs(nativeEvent.pageX - began.x) < PULL) void look();
          },
          onTouchCancel: () => {
            finger.current = null;
          },
        }
      : {},
  };
}

export type ConversationProps<T> = {
  /** Look for what is new. It is asked for by pulling up at the end, which cannot be the only way:
   * the screen also gives it a button, in its menu. */
  onRefresh?: () => Promise<unknown> | void;
  head?: ReactNode;
  items: T[];
  keyOf?: (item: T, index: number) => string;
  render: (item: T, index: number) => ReactElement | null;
  /** In place of the messages while there are none. */
  empty?: ReactElement;
  /** After the last message: the answer on its way. */
  tail?: ReactElement;
  /** Before the first message, and scrolling with them. */
  top?: ReactElement;
  /** An answer is on its way: its growth is followed. */
  follow?: boolean;
  /** Changes when a message is added. */
  at: string | number;
  /** A new one always shows the end, wherever the reader is: what they sent themselves. */
  sent?: string | number;
  /** A new message taller than the list is shown from its beginning, and not at its end: for
   * answers that are read from the top. Without it the end is always shown. */
  startOfLong?: boolean;
  /** The composer, and what stands over it. */
  children?: ReactNode;
  label?: string;
};

export function Conversation<T>({ onRefresh, head, items, keyOf, render, empty, top, tail, follow = false, at, sent, startOfLong = false, children, label }: ConversationProps<T>) {
  const { list, atEnd, toEnd, onContentSizeChange, onScroll, onLayout, onLastLayout } = useStickToEnd(at, follow, items.length, startOfLong);
  const styles = useChatStyles(makeStyles);
  const { looking, moved, on } = usePullAtEnd(onRefresh);
  useEffect(() => {
    if (looking) toEnd();
  }, [looking, toEnd]);
  useEffect(() => {
    if (sent === undefined) return;
    atEnd.current = true;
    toEnd();
  }, [sent, atEnd, toEnd]);
  return (
    // Android draws edge to edge, so the window no longer shrinks for the keyboard. The offset is
    // measured: under a header of its own, or over a tab bar, the place on the screen differs.
    <KeyboardAvoidingView style={{ flex: 1 }} behavior="padding" automaticOffset>
      {head}
      <View style={{ flex: 1 }} accessibilityLabel={label}>
        <FlatList
          ref={list}
          data={items}
          keyExtractor={keyOf ?? ((_, index) => String(index))}
          contentContainerStyle={{ padding: EDGE, gap: 10 }}
          // Every message laid out at once: the end is where it is.
          initialNumToRender={Math.max(10, items.length)}
          onContentSizeChange={onContentSizeChange}
          onLayout={onLayout}
          onScroll={(event) => {
            onScroll(event);
            moved(event.nativeEvent);
          }}
          {...on}
          scrollEventThrottle={100}
          // A tap on a button of a message acts at once, with the keyboard up too.
          keyboardShouldPersistTaps="handled"
          ListHeaderComponent={top}
          ListEmptyComponent={empty}
          renderItem={({ item, index }) =>
            startOfLong ? <View onLayout={index === items.length - 1 ? (event) => onLastLayout(event.nativeEvent.layout.height) : undefined}>{render(item, index)}</View> : render(item, index)
          }
          onScrollToIndexFailed={() => undefined}
          ListFooterComponent={
            <>
              {tail}
              {looking ? (
                <View style={styles.looking} accessibilityLiveRegion="polite">
                  <ActivityIndicator size="small" color={styles.lookingText.color} />
                  <Text style={styles.lookingText}>Looking for new messages…</Text>
                </View>
              ) : null}
            </>
          }
        />
      </View>
      {children}
    </KeyboardAvoidingView>
  );
}

const makeStyles = (c: ChatColors) =>
  StyleSheet.create({
    looking: { flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 10, paddingVertical: 12 },
    lookingText: { color: c.muted, fontSize: 14 },
  });
