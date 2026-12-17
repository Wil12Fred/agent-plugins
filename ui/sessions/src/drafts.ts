/* What was written and not sent, by the session it is for: gone back from and opened again, it is
 * there. In memory only: nothing of a conversation is kept on the phone, so it ends with the app. */

import { useCallback, useState } from "react";

const kept = new Map<string, string>();

export function draftOf(key: string): string {
  return kept.get(key) ?? "";
}

export function keepDraft(key: string, text: string): void {
  if (text.trim()) kept.set(key, text);
  else kept.delete(key);
}

/** Another server's sessions are others. */
export function forgetDrafts(): void {
  kept.clear();
}

/** What did not go is given back, before what was written meanwhile. */
export function givenBack(text: string, now: string): string {
  return now.trim() ? `${text}\n${now}` : text;
}

/** As `useState`, kept when the screen goes. It can be set after that too: a message that fails
 * when the person has left is there when they come back. */
export function useDraft(key: string): [string, (next: string | ((now: string) => string)) => void] {
  const [text, setText] = useState(() => draftOf(key));
  const set = useCallback(
    (next: string | ((now: string) => string)) => {
      const value = typeof next === "function" ? next(draftOf(key)) : next;
      keepDraft(key, value);
      setText(value);
    },
    [key],
  );
  return [text, set];
}
