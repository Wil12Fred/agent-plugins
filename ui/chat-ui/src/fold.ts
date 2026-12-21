/* The beginning of a long message, by the lines it would take on a phone. */

/** Letters in a line of a phone's width, more or less. */
const WIDTH = 40;
/** A longer one is cut to `KEPT`: the room between them, so that no button hides only a few lines. */
const MOST = 18;
const KEPT = 12;

/** The first lines of a long text; null when it is short enough to be shown whole. It is cut at the
 * end of a line, or of a word where one line is all there is. */
export function folded(text: string): string | null {
  const lines = text.trim().split("\n");
  let code = false;
  // Code does not wrap: it scrolls to the side.
  const sizes = lines.map((line) => {
    const fence = /^\s*(```|~~~)/.test(line);
    if (fence) code = !code;
    return fence || code ? 1 : Math.max(1, Math.ceil(line.length / WIDTH));
  });
  if (sizes.reduce((all, size) => all + size, 0) <= MOST) return null;
  let room = KEPT;
  let kept = 0;
  while (kept < lines.length && sizes[kept] <= room) {
    room -= sizes[kept];
    kept += 1;
  }
  if (kept) return lines.slice(0, kept).join("\n").trimEnd();
  const start = lines[0].slice(0, KEPT * WIDTH);
  return `${start.replace(/\s+\S*$/, "")}…`;
}
