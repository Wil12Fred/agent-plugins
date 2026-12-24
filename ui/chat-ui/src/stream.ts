/* An answer as it is written. Both servers speak the same: `text/event-stream`, frames of
 * `event: <name>` and `data:` lines parted by a blank line, with `: ping` comments that keep the
 * connection open. React Native's `fetch` cannot read a body as it arrives on Android, so it is
 * read from `XMLHttpRequest` progress, which every platform delivers. */

/** `id`: the frame's own, when the server gives one; a stream made again asks for what came after it. */
export type SseFrame = { event: string; data: string; id?: string };

/** The complete frames in `buffer`, and the tail to keep for the next chunk. */
export function parseSse(buffer: string): { frames: SseFrame[]; rest: string } {
  const frames: SseFrame[] = [];
  const text = buffer.replace(/\r\n?/g, "\n");
  let start = 0;
  for (;;) {
    const end = text.indexOf("\n\n", start);
    if (end < 0) break;
    const frame = frameOf(text.slice(start, end));
    if (frame) frames.push(frame);
    start = end + 2;
  }
  return { frames, rest: text.slice(start) };
}

function frameOf(block: string): SseFrame | null {
  let event = "message";
  let id: string | undefined;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
    else if (field === "id") id = value;
  }
  return data.length ? { event, data: data.join("\n"), ...(id !== undefined ? { id } : {}) } : null;
}

/** Takes chunks as they arrive and hands back each frame once it is whole. */
export class SseDecoder {
  private rest = "";

  push(chunk: string): SseFrame[] {
    const { frames, rest } = parseSse(this.rest + chunk);
    this.rest = rest;
    return frames;
  }

  /** The stream closed: a last frame without its blank line still counts. */
  end(): SseFrame[] {
    const tail = this.rest;
    this.rest = "";
    return tail.trim() ? parseSse(`${tail}\n\n`).frames : [];
  }
}

/** The part of XMLHttpRequest that is used; tests hand in their own. */
export type XhrLike = {
  open: (method: string, url: string) => void;
  setRequestHeader: (name: string, value: string) => void;
  send: (body: string) => void;
  abort: () => void;
  getResponseHeader: (name: string) => string | null;
  readonly status: number;
  readonly responseText: string;
  onprogress: ((event?: unknown) => void) | null;
  onload: ((event?: unknown) => void) | null;
  onerror: ((event?: unknown) => void) | null;
  onabort: ((event?: unknown) => void) | null;
};

/** Why there are no more frames. `answered`: the server did not stream; that is what it said. */
export type StreamEnd = { why: "closed" | "silent" | "network" | "aborted" } | { why: "answered"; status: number; body: string };

/** POST `body` and follow the answer. `onEnd` comes once, unless `stop()` came first: call it
 * when the frame that ends the answer has been read. `idleMs` without a byte, pings included,
 * and the answer is lost. */
export function openStream(
  xhr: XhrLike,
  request: { url: string; headers: Record<string, string>; body: string; idleMs: number },
  onFrame: (frame: SseFrame) => void,
  onEnd: (end: StreamEnd) => void,
): { abort: () => void; stop: () => void } {
  const decoder = new SseDecoder();
  let seen = 0;
  let over = false;
  let idle: ReturnType<typeof setTimeout> | undefined;
  const stop = () => {
    over = true;
    clearTimeout(idle);
  };
  const end = (how: StreamEnd) => {
    if (over) return;
    stop();
    onEnd(how);
  };
  const touch = () => {
    clearTimeout(idle);
    if (over) return;
    idle = setTimeout(() => {
      end({ why: "silent" });
      xhr.abort();
    }, request.idleMs);
  };
  const streaming = () => xhr.status === 200 && /event-stream/i.test(xhr.getResponseHeader("Content-Type") || "");
  const hand = (frames: SseFrame[]) => {
    for (const frame of frames) if (!over) onFrame(frame);
  };
  const read = () => {
    const all = xhr.responseText || "";
    const chunk = all.slice(seen);
    seen = all.length;
    if (chunk) hand(decoder.push(chunk));
  };
  xhr.onprogress = () => {
    touch();
    if (streaming()) read();
  };
  xhr.onload = () => {
    if (!streaming()) return end({ why: "answered", status: xhr.status, body: xhr.responseText || "" });
    read();
    hand(decoder.end());
    end({ why: "closed" });
  };
  xhr.onerror = () => end({ why: "network" });
  xhr.onabort = () => end({ why: "aborted" });
  try {
    xhr.open("POST", request.url);
    for (const [name, value] of Object.entries(request.headers)) xhr.setRequestHeader(name, value);
    xhr.setRequestHeader("Accept", "text/event-stream");
    touch();
    xhr.send(request.body);
  } catch {
    end({ why: "network" });
  }
  return {
    stop,
    abort: () => {
      end({ why: "aborted" });
      xhr.abort();
    },
  };
}
