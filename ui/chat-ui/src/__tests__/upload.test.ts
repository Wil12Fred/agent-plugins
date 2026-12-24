/* A file that did not reach the server is sent again; what the server refused is not. */

import { AGAIN_MS, MOST_TRIES, uploadFile } from "../upload";

type Fake = { onload?: () => void; onerror?: () => void; status: number; responseText: string; readyState: number; sent: number };
const made: Fake[] = [];
let answers: ("lost" | number)[] = [];

class FakeXhr {
  onload?: () => void;
  onerror?: () => void;
  ontimeout?: () => void;
  onabort?: () => void;
  status = 0;
  responseText = "";
  readyState = 0;
  timeout = 0;
  sent = 0;
  constructor() {
    made.push(this as unknown as Fake);
  }
  open() {}
  setRequestHeader() {}
  send() {
    this.sent += 1;
    const answer = answers.shift() ?? "lost";
    setTimeout(() => {
      this.readyState = 4;
      if (answer === "lost") return this.onerror?.();
      this.status = answer;
      this.responseText = answer === 201 ? JSON.stringify({ id: "f1" }) : JSON.stringify({ error: { message: "too big" } });
      this.onload?.();
    }, 10);
  }
  abort() {
    this.onabort?.();
  }
}

const file = { uri: "file:///p.jpg", name: "p.jpg", type: "image/jpeg" };
const send = () => uploadFile("http://s/v1/files", {}, file, (status) => `refused ${status}`);

beforeEach(() => {
  jest.useFakeTimers();
  made.length = 0;
  (global as unknown as { XMLHttpRequest: unknown }).XMLHttpRequest = FakeXhr;
});
afterEach(() => jest.useRealTimers());

it("sends again one that did not reach the server, and it arrives", async () => {
  // 2026-12-24: one picture of several failed now and then, and went on Retry; the server had seen
  // nothing of the failed one.
  answers = ["lost", "lost", 201];
  const result = send().result;
  await jest.advanceTimersByTimeAsync(10 + AGAIN_MS + 10 + AGAIN_MS + 10);
  await expect(result).resolves.toEqual({ id: "f1" });
  expect(made).toHaveLength(3);
});

it("says how many tries there were when none reached it", async () => {
  answers = Array(MOST_TRIES).fill("lost");
  const result = send().result;
  const caught = expect(result).rejects.toEqual({ message: expect.stringMatching(/^The file could not be sent: the server was not reached \(3 tries, the last after \d+\.\d s\)\.$/) });
  await jest.advanceTimersByTimeAsync((10 + AGAIN_MS) * MOST_TRIES);
  await caught;
  expect(made).toHaveLength(MOST_TRIES);
});

it("does not send again what the server refused", async () => {
  // The control: its own words, once.
  answers = [413];
  const caught = expect(send().result).rejects.toEqual({ message: "refused 413" });
  await jest.advanceTimersByTimeAsync(10 + AGAIN_MS * 2);
  await caught;
  expect(made).toHaveLength(1);
});

it("stops between two tries when it is taken back", async () => {
  answers = ["lost", 201];
  const upload = send();
  await jest.advanceTimersByTimeAsync(10);
  upload.abort();
  await expect(upload.result).rejects.toEqual({ message: "Not sent." });
  await jest.advanceTimersByTimeAsync(AGAIN_MS * 2);
  expect(made).toHaveLength(1);
});
