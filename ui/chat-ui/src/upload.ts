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

/** Send one file to the server. XMLHttpRequest takes a file's address as a body on Android and iOS,
 * so the file is never read into memory here. `refusal` reads the server's own words. */
export function uploadFile(url: string, headers: Record<string, string>, file: LocalFile, refusal: (status: number, payload: unknown) => string): Upload {
  const xhr = new XMLHttpRequest();
  const result = new Promise<KeptFile>((resolve, reject) => {
    xhr.onload = () => {
      let payload: unknown = null;
      try {
        payload = JSON.parse(xhr.responseText || "null");
      } catch {
        /* not JSON */
      }
      if (xhr.status === 201) resolve(payload as KeptFile);
      else reject({ message: refusal(xhr.status, payload) });
    };
    const lost = (message: string) => () => reject({ message });
    xhr.onerror = lost("The file could not be sent.");
    xhr.ontimeout = lost("The file took too long.");
    xhr.onabort = lost("Not sent.");
    xhr.open("POST", url);
    xhr.timeout = UPLOAD_TIMEOUT_MS;
    for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value);
    xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
    xhr.send(file.body ?? ({ uri: file.uri, name: file.name, type: file.type } as unknown as Blob));
  });
  return { result, abort: () => xhr.abort() };
}
