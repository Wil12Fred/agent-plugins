/* A picture is fetched once, with the app's headers, and kept in memory while it is on the screen:
 * the chat, the whole view and its larger size are then the same bytes, also with the connection
 * gone. A phone's sound player sends the headers itself and plays while it loads. */

import { useEffect, useState } from "react";

import { FETCH_SOUND, keep } from "./keep";
import { type Media, type MediaSource } from "./media-types";

const TIMEOUT_MS = 60_000;

export type Fetched = { source: MediaSource | null; failed: boolean };

const WAITING: Fetched = { source: null, failed: false };

export function useFetched(source: MediaSource, kind: Media["kind"], attempt: number): Fetched {
  const { uri } = source;
  const headers = source.headers ? JSON.stringify(source.headers) : "";
  const fetches = kind === "image" ? headers !== "" : FETCH_SOUND && headers !== "";
  const [got, setGot] = useState<Fetched>(WAITING);
  useEffect(() => {
    if (!fetches) return undefined;
    const gone = new AbortController();
    const timer = setTimeout(() => gone.abort(), TIMEOUT_MS);
    let live = true;
    let release = () => {};
    setGot(WAITING);
    // A redirect would lead to an address the app did not accept. (A phone's sound player,
    // which is not fetched here, follows one.)
    fetch(uri, { headers: JSON.parse(headers) as Record<string, string>, signal: gone.signal, redirect: "error" })
      .then(async (answer) => {
        if (!answer.ok) throw new Error(String(answer.status));
        const kept = await keep(await answer.blob());
        if (!live) return kept.release();
        release = kept.release;
        setGot({ source: { uri: kept.uri }, failed: false });
      })
      .catch(() => {
        if (live) setGot({ source: null, failed: true });
      })
      .finally(() => clearTimeout(timer));
    return () => {
      live = false;
      clearTimeout(timer);
      gone.abort();
      release();
    };
  }, [uri, headers, fetches, attempt]);
  return fetches ? got : { source, failed: false };
}
