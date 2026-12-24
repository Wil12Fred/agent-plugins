/* A file on its way to the server, before the message it goes with. Both servers keep files the same
 * way (`packages/chat-files`); where they are sent and with what key is each app's. */

/** A file the server kept, ready to go with a message. `said`: the words heard in a recording. */
export type KeptFile = { id: string; name: string; type: string; size: number; seconds: number | null; said: string; note: string };
/** A file on this device: where it is, or on the web the file itself. */
export type LocalFile = { uri: string; name: string; type: string; body?: Blob };
export type Upload = { result: Promise<KeptFile>; abort: () => void };
/** What an app gives so that files can be attached. */
export type FileDoor = { upload: (file: LocalFile) => Upload; drop: (id: string) => Promise<unknown> };

/** Files that go with one message, at most: the server's own limit. */
export const MOST_FILES = 10;

/** Under an attached file's name: its size, and what was heard in it or why nothing was. */
export function noteOf(kept: { size: number; seconds: number | null; said: string; note: string }): string {
  const size = kept.size >= 1e6 ? `${(kept.size / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(kept.size / 1e3))} kB`;
  const length = kept.seconds ? ` · ${Math.round(kept.seconds)} s` : "";
  const heard = kept.said ? ` · “${kept.said}”` : kept.note ? ` · ${kept.note}` : "";
  return size + length + heard;
}

/** A video takes its time over Wi-Fi, and the server then takes frames of it and transcribes it. */
const UPLOAD_TIMEOUT_MS = 10 * 60_000;

/** A file that did not reach the server is sent again, so many times in all, this far apart. The
 * phone's network can drop one now and then: it reached the server on Retry, and the server had
 * seen nothing of the one that failed (2026-12-24). What the server refuses is not sent again. */
export const MOST_TRIES = 3;
export const AGAIN_MS = 1500;

/** Send one file to the server. XMLHttpRequest takes a file's address as a body on Android and iOS,
 * so the file is never read into memory here. `refusal` reads the server's own words. */
export function uploadFile(url: string, headers: Record<string, string>, file: LocalFile, refusal: (status: number, payload: unknown) => string): Upload {
  let xhr: XMLHttpRequest | null = null;
  let stopped = false;
  let wait: ReturnType<typeof setTimeout> | undefined;
  let fail: (why: { message: string }) => void = () => {};
  const result = new Promise<KeptFile>((resolve, reject) => {
    fail = reject;
    const attempt = (tries: number) => {
      const one = new XMLHttpRequest();
      xhr = one;
      const began = Date.now();
      one.onload = () => {
        let payload: unknown = null;
        try {
          payload = JSON.parse(one.responseText || "null");
        } catch {
          /* not JSON */
        }
        if (one.status === 201) resolve(payload as KeptFile);
        else reject({ message: refusal(one.status, payload) });
      };
      one.onerror = () => {
        if (stopped) return reject({ message: "Not sent." });
        if (tries < MOST_TRIES) {
          wait = setTimeout(() => {
            wait = undefined;
            attempt(tries + 1);
          }, AGAIN_MS);
          return;
        }
        // How long the last one took tells a network that gave up at once from one that hung.
        const seconds = ((Date.now() - began) / 1000).toFixed(1);
        reject({ message: `The file could not be sent: the server was not reached (${tries} tries, the last after ${seconds} s).` });
      };
      one.ontimeout = () => reject({ message: "The file took too long." });
      one.onabort = () => reject({ message: "Not sent." });
      one.open("POST", url);
      one.timeout = UPLOAD_TIMEOUT_MS;
      for (const [name, value] of Object.entries(headers)) one.setRequestHeader(name, value);
      one.setRequestHeader("Content-Type", file.type || "application/octet-stream");
      one.send(file.body ?? ({ uri: file.uri, name: file.name, type: file.type } as unknown as Blob));
    };
    attempt(1);
  });
  return {
    result,
    abort: () => {
      stopped = true;
      if (wait !== undefined) {
        // Between two tries nothing is on its way, so it is said here.
        clearTimeout(wait);
        return fail({ message: "Not sent." });
      }
      xhr?.abort();
    },
  };
}
