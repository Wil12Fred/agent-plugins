/* A picture or a recording that is part of an answer, and the sums its drawing needs. No React. */

export type Media = {
  kind: "image" | "audio";
  /** As the app's server gave it; only the app's `ResolveMedia` reads it. */
  url: string;
  /** What it shows or says: read aloud, and shown in its place when it cannot be. */
  alt: string;
  /** Only the proportions count: a picture takes the width there is. */
  width?: number;
  height?: number;
  seconds?: number;
  /** What a recording says, shown when it is asked for: not in `alt`, which is read before it. */
  words?: string;
  credit?: string;
};

export type MediaSource = { uri: string; headers?: Record<string, string> };

/** Where a url is fetched from, or null to refuse it. An answer is a model's words: without this
 * it could make the phone call any server. */
export type ResolveMedia = (url: string) => MediaSource | null;

const TALLEST = 420;
const WIDEST = 560;

/** The place a picture takes, known before it loads. Width over height is kept between 1:3 and
 * 3:1, so that what stands there meanwhile can be read and pressed; the picture is fitted inside. */
export function frameOf({ width, height }: Pick<Media, "width" | "height">): { aspectRatio: number; maxWidth: number } {
  const known = width && height && width > 0 && height > 0 && Number.isFinite(width / height);
  const aspectRatio = Math.min(3, Math.max(1 / 3, known ? width / height : 4 / 3));
  return { aspectRatio, maxWidth: Math.min(WIDEST, Math.round(TALLEST * aspectRatio)) };
}

/** The most a picture grows with the font size: as much as the enlarged view's "Larger". */
export const MOST_GROWN = 2.5;

/** A picture's width at a font scale above 1 (STUDY-0208): its place times the scale, so the words
 * drawn in it grow as the words around it do, and it scrolls across inside its place. Null at 1.0,
 * or before the place is known: it takes its place, as before. */
export function grownWidth(place: number, fontScale: number): number | null {
  const scale = Math.min(MOST_GROWN, fontScale || 1);
  if (!(place > 0) || scale < 1.05) return null;
  return Math.round(place * scale);
}

/** The enlarged view's two sizes, times the picture fitted to the screen: it opens no smaller than
 * the grown picture was, and "Larger" is always larger than that. */
export function wholeSizes(fontScale: number): { open: number; larger: number } {
  const scale = Math.max(1, fontScale || 1);
  return { open: scale, larger: Math.max(MOST_GROWN, scale + 1) };
}

/** `1:05`. Empty when the length is not known. */
export function clock(seconds: number | undefined): string {
  if (seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return "";
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

/** One recording at a time: whoever starts stops the one before. */
export function oneAtATime() {
  // A stop may carry `resume`: what to do when the sound that replaced it ends (a suspended
  // voice reopens its microphone). It is carried to the replacing sound, never copied, and kept
  // here rather than on the callers' functions, so a stop reused across plays holds no stale one.
  type Stop = (() => void) & { resume?: () => void };
  let current: Stop | null = null;
  const pending = new WeakMap<Stop, () => void>();
  const take = (stop: Stop): (() => void) | undefined => {
    const carried = pending.get(stop) ?? stop.resume;
    pending.delete(stop);
    return carried;
  };
  return {
    start(stop: Stop) {
      if (current && current !== stop) {
        const carried = take(current);
        current();
        if (carried && !stop.resume) pending.set(stop, carried);
      }
      current = stop;
    },
    end(stop: Stop) {
      if (current !== stop) return;
      current = null;
      const carried = pending.get(stop);
      pending.delete(stop);
      carried?.();
    },
    /** Silence, whoever it is. */
    stop() {
      const last = current;
      current = null;
      if (last) pending.delete(last);
      last?.();
    },
  };
}
