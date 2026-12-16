/* How full a conversation is: what the model holds of the most it can. */

/** A token count as the header writes it: 950, 9.2k, 12.4k, 272k, 1.05M. */
export function formatTokens(count: number): string {
  const n = Math.max(0, Math.round(count));
  if (n < 1000) return String(n);
  if (n < 100_000) return `${trimZero((n / 1000).toFixed(1))}k`;
  if (n < 1_000_000) return `${Math.round(n / 1000)}k`;
  return `${trimZero((n / 1_000_000).toFixed(2))}M`;
}

function trimZero(text: string): string {
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

/** What the header shows of the context: `{text, share, words}` - "12.4k /
 * 272k tokens", the share of the window used (0..1, null when the window is
 * unknown) and the same in words for a screen reader. Null before any answer
 * has said how many tokens there are. */
export type ContextGauge = { text: string; share: number | null; words: string; level: "ok" | "high" | "full" };

/** At or above these shares of the window the meter warns, then is full. */
export const CONTEXT_HIGH = 0.8;
export const CONTEXT_FULL = 0.95;

export function contextGauge(tokens: number | null | undefined, window: number | null | undefined): ContextGauge | null {
  const known = (n: unknown): n is number => typeof n === "number" && Number.isFinite(n);
  if (!known(tokens) || tokens < 0) {
    // No answer measured yet in this chat (a new chat, or one from before the
    // header): still say the model's limit, so the header is never silent.
    if (!known(window) || window <= 0) return null;
    return {
      text: `– / ${formatTokens(window)} tokens`,
      share: 0,
      words: `context used not known yet; the limit is ${Math.round(window).toLocaleString("en-US")} tokens`,
      level: "ok",
    };
  }
  const used = Math.round(tokens);
  const plain = (n: number) => n.toLocaleString("en-US");
  if (typeof window !== "number" || !Number.isFinite(window) || window <= 0) {
    return { text: `${formatTokens(used)} tokens`, share: null, words: `${plain(used)} tokens of context used`, level: "ok" };
  }
  const share = Math.min(1, used / window);
  const percent = Math.round(share * 100);
  return {
    text: `${formatTokens(used)} / ${formatTokens(window)} tokens`,
    share,
    words: `${plain(used)} of ${plain(Math.round(window))} tokens of context used, ${percent} percent`,
    level: share >= CONTEXT_FULL ? "full" : share >= CONTEXT_HIGH ? "high" : "ok",
  };
}
