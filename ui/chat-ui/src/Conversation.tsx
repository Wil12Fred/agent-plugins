/* A conversation on the whole screen: a head that stays, the messages, and what is written with,
 * always at the bottom and above the keyboard. Both apps' chats are this one. */

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ComponentRef, type ReactElement, type ReactNode } from "react";
import { ActivityIndicator, FlatList, Platform, StyleSheet, Text, View, type GestureResponderEvent, type LayoutChangeEvent, type NativeScrollEvent, type NativeSyntheticEvent } from "react-native";
import { KeyboardAvoidingView } from "react-native-keyboard-controller";

import { Hold } from "./hold";
import { useChatStyles, type ChatColors } from "./theme";

/** How long after opening, or after a new message, the list may still be laying itself out. */
const SETTLE_MS = 1000;
/** The room around the messages. */
const EDGE = 16;
/** The room between two of them. */
const GAP = 10;

/** Keeps a conversation at its last message: when it opens and when ``key`` changes (a new
 * message), for as long as it is still being laid out, and all along while ``follow`` (an answer
 * streams in).
 * A change of size at another time moves nothing: something was opened in order to be read.
 * Only while the reader is at the end: whoever scrolled up to read is not thrown back down. */
function useStickToEnd(key: string | number, follow: boolean) {
  const list = useRef<FlatList>(null);
  const settling = useRef(0);
  const atEnd = useRef(true);
  const last = useRef(0);
  /** An answer is held by its first line (`useHeldStart`): nothing goes to the end meanwhile. */
  const held = useRef(false);
  // The scroll view's own end. The list's `scrollToEnd` adds up its rows, without the padding under
  // the last one: it stopped short, with the end of the last message behind the composer.
  const toEnd = useCallback(() => {
    requestAnimationFrame(() => {
      if (!held.current) scrollerOf(list.current)?.scrollToEnd?.({ animated: false });
    });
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
  const onLayout = useCallback(() => {
    if (atEnd.current) toEnd();
  }, [toEnd]);
  return { list, atEnd, held, settling, toEnd, onContentSizeChange, onScroll, onLayout };
}

type Scroller = { scrollToEnd?: (how: { animated: boolean }) => void; scrollTo?: (to: { y: number; animated: boolean }) => void; getInnerViewRef?: () => unknown };

const scrollerOf = (list: FlatList | null) => list?.getScrollResponder() as Scroller | null | undefined;

/** Where a message is in the list's content, as it is laid out now. */
function placeOf(view: ComponentRef<typeof View>, inner: unknown, then: (top: number, height: number) => void) {
  if (Platform.OS === "web") {
    const [own, all] = [view, inner].map((one) => (one as unknown as HTMLElement).getBoundingClientRect());
    return then(own.top - all.top, own.height);
  }
  view.measureLayout(inner as Parameters<ComponentRef<typeof View>["measureLayout"]>[0], (_x, y, _width, height) => then(y, height), () => undefined);
}

/** A scroll this soon after ours may still be the news of an older one. */
const ECHO_MS = 250;

/** An answer taller than the list is read from its top. While it streams its end is followed only
 * until its first line reaches the top of the list; there it is held, and the rest grows below. It
 * stays there when the answer ends and becomes a message, whatever changes over it in that same
 * moment. A scroll by hand ends the holding, for that answer. */
function useHeldStart(on: boolean, stick: ReturnType<typeof useStickToEnd>, { count, follow, sent }: { count: number; follow: boolean; sent?: string | number }) {
  const { list, atEnd, held, settling } = stick;
  const tail = useRef<ComponentRef<typeof View>>(null);
  const lastItem = useRef<ComponentRef<typeof View>>(null);
  /** The answer: the one under way, or the message it became. */
  const answer = useRef<"tail" | "item" | null>(null);
  const released = useRef(false);
  const room = useRef(0);
  const content = useRef(0);
  /** `early`: asked before the list had grown enough to go there; it is asked again when it has. */
  const target = useRef({ y: 0, at: 0, early: false });
  const seen = useRef(0);
  const before = useRef({ count, follow, sent });

  const place = useCallback(() => {
    const view = answer.current === "tail" ? tail.current : answer.current === "item" ? lastItem.current : null;
    const scroller = scrollerOf(list.current);
    const inner = scroller?.getInnerViewRef?.();
    if (!on || !view || !inner || !room.current || released.current) return;
    // One that is over and was not held is placed only while it is being laid out: what is opened
    // in it later was opened in order to be read.
    if (!held.current && (!atEnd.current || (answer.current === "item" && Date.now() > settling.current))) return;
    placeOf(view, inner, (top, height) => {
      if (!held.current && height + 2 * EDGE <= room.current) return;
      const end = Math.max(content.current, top + height + EDGE) - room.current;
      const y = Math.max(0, Math.min(top - EDGE, end));
      const moved = !held.current || target.current.early || Math.abs(y - target.current.y) > 1;
      held.current = true;
      atEnd.current = false;
      if (!moved) return;
      target.current = { y, at: Date.now(), early: y > content.current - room.current + 1 };
      scroller?.scrollTo?.({ y, animated: false });
    });
  }, [on, list, atEnd, held, settling]);

  // In the same moment as what changed is drawn: later, it would be seen elsewhere first.
  useLayoutEffect(() => {
    const was = before.current;
    before.current = { count, follow, sent };
    if (!on) return;
    const begins = follow && !was.follow;
    const ends = was.follow && !follow;
    const asked = sent !== undefined && sent !== was.sent;
    if (begins || asked) {
      held.current = false;
      released.current = false;
      answer.current = follow ? "tail" : null;
    } else if (count > was.count && was.count > 0 && !follow) {
      if (!ends) {
        released.current = false;
        held.current = false;
      }
      answer.current = "item";
      if (atEnd.current) settling.current = Date.now() + SETTLE_MS;
    }
    place();
  });

  return {
    tail,
    lastItem,
    onContentSizeChange: (height: number) => {
      content.current = height;
      place();
    },
    onLayout: (event: LayoutChangeEvent) => {
      room.current = event.nativeEvent.layout.height;
      place();
    },
    /** The finger took the list. */
    release: () => {
      if (!held.current) return;
      held.current = false;
      released.current = true;
    },
    /** The list moved. Nothing tells of a wheel, a key or a screen reader but where it is now. */
    scrolled: (y: number) => {
      if (held.current && Date.now() - target.current.at > ECHO_MS && Math.abs(y - target.current.y) > 8) {
        held.current = false;
        released.current = true;
      }
      // Up is away from the end, also when the end is still near: the growth must not take it back.
      if (released.current && y < seen.current - 1) atEnd.current = false;
      seen.current = y;
    },
  };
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
  /** Over one message, and no part of it: the day that begins there. */
  before?: (item: T, index: number) => ReactElement | null;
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
  /** An answer taller than the list is read from its top: while it streams (`follow`, in `tail`) its
   * first line stops at the top of the list, and stays there when it becomes the last item. Draw
   * both alike, with nothing over the answer in `tail`. Without it the end is always shown. */
  startOfLong?: boolean;
  /** The composer, and what stands over it. */
  children?: ReactNode;
  label?: string;
  /** How far the bottom of the conversation is from the bottom of the screen, when the app knows
   * it: 0 for one that fills the screen down to its end. Given, it is used as it is. Not given, it
   * is measured, and on Android the measure can come back without the status bar on the first
   * keyboard after the app opens (seen on 2026-12-24 on a phone and an emulator): the room left for
   * the keyboard was short by that much, and the composer's buttons went under the keyboard. */
  keyboardOffset?: number;
};

export function Conversation<T>({ onRefresh, head, items, keyOf, render, before, empty, top, tail, follow = false, at, sent, startOfLong = false, children, label, keyboardOffset }: ConversationProps<T>) {
  const stick = useStickToEnd(at, follow);
  const { list, atEnd, settling, toEnd, onContentSizeChange, onScroll, onLayout } = stick;
  const start = useHeldStart(startOfLong, stick, { count: items.length, follow, sent });
  const styles = useChatStyles(makeStyles);
  const { looking, moved, on } = usePullAtEnd(onRefresh);
  /** Something is about to be opened by its reader: its growth is not followed. */
  const hold = useCallback(() => {
    atEnd.current = false;
    settling.current = 0;
  }, [atEnd, settling]);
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
    <KeyboardAvoidingView style={{ flex: 1 }} behavior="padding" {...(keyboardOffset === undefined ? { automaticOffset: true } : { keyboardVerticalOffset: keyboardOffset })}>
      {head}
      <View style={{ flex: 1 }} accessibilityLabel={label}>
        <Hold.Provider value={hold}>
        <FlatList
          ref={list}
          data={items}
          keyExtractor={keyOf ?? ((_, index) => String(index))}
          contentContainerStyle={{ padding: EDGE, gap: GAP }}
          // Every message laid out at once: the end is where it is.
          initialNumToRender={Math.max(10, items.length)}
          onContentSizeChange={(_width, height) => {
            start.onContentSizeChange(height);
            onContentSizeChange();
          }}
          onLayout={(event) => {
            start.onLayout(event);
            onLayout();
          }}
          onScroll={(event) => {
            onScroll(event);
            start.scrolled(event.nativeEvent.contentOffset.y);
            moved(event.nativeEvent);
          }}
          {...on}
          onScrollBeginDrag={(event) => {
            start.release();
            on.onScrollBeginDrag?.(event);
          }}
          scrollEventThrottle={100}
          // A tap on a button of a message acts at once, with the keyboard up too.
          keyboardShouldPersistTaps="handled"
          ListHeaderComponent={top}
          ListEmptyComponent={empty}
          renderItem={({ item, index }) => {
            const over = before?.(item, index);
            const message = startOfLong ? <View ref={index === items.length - 1 ? start.lastItem : undefined} collapsable={false}>{render(item, index)}</View> : render(item, index);
            // Outside what is held at the top: a long answer is read from its own first line.
            return over ? (
              <View style={{ gap: GAP }}>
                {over}
                {message}
              </View>
            ) : message;
          }}
          ListFooterComponent={
            <>
              {startOfLong && tail ? (
                <View ref={start.tail} collapsable={false}>
                  {tail}
                </View>
              ) : (
                tail
              )}
              {looking ? (
                <View style={styles.looking} accessibilityLiveRegion="polite">
                  <ActivityIndicator size="small" color={styles.lookingText.color} />
                  <Text style={styles.lookingText}>Looking for new messages…</Text>
                </View>
              ) : null}
            </>
          }
        />
        </Hold.Provider>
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
