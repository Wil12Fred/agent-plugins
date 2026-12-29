import { voiceApiOf } from "../api";

/** An XMLHttpRequest that answers as it is told, and keeps what it was sent. */
class FakeXhr {
  status = 0;
  responseText = "";
  timeout = 0;
  sent: unknown = null;
  url = "";
  headers: Record<string, string> = {};
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ontimeout: (() => void) | null = null;
  constructor(private readonly answer: { status: number; body: unknown } | "offline") {}
  open(_method: string, url: string) {
    this.url = url;
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  send(body: unknown) {
    this.sent = body;
    if (this.answer === "offline") return this.onerror?.();
    this.status = this.answer.status;
    this.responseText = JSON.stringify(this.answer.body);
    this.onload?.();
  }
}

const connection = { base: "http://pc:8771", token: "t" };
const hear = (answer: ConstructorParameters<typeof FakeXhr>[0]) => {
  const made: FakeXhr[] = [];
  const api = voiceApiOf(connection, () => {
    const one = new FakeXhr(answer);
    made.push(one);
    return one as unknown as XMLHttpRequest;
  });
  return { result: api.hear({ uri: "file:///turn.m4a", type: "audio/mp4" }), made };
};

describe("voiceApiOf().hear", () => {
  /** Rule: a spoken turn goes to `POST /v1/hear` as the body, a phone's file by its address, and its
   * words come back. Controls: silence is "nothing_heard", so the loop listens again rather than
   * failing; the server's own error code is kept; an unreached server says so. */
  it("sends the turn and gives back its words", async () => {
    const { result, made } = hear({ status: 200, body: { text: " hola " } });
    await expect(result).resolves.toEqual({ text: "hola" });
    expect(made[0].url).toBe("http://pc:8771/v1/hear");
    expect(made[0].headers).toMatchObject({ Authorization: "Bearer t", "Content-Type": "audio/mp4" });
    expect(made[0].sent).toEqual({ uri: "file:///turn.m4a", name: "turn", type: "audio/mp4" });
  });

  it("says what went wrong, and silence is no failure of the ear", async () => {
    await expect(hear({ status: 200, body: { text: "" } }).result).rejects.toMatchObject({ code: "nothing_heard" });
    await expect(hear({ status: 501, body: { error: { code: "no_ear", message: "no transcriber is set on the PC" } } }).result).rejects.toEqual({ code: "no_ear", message: "no transcriber is set on the PC" });
    await expect(hear("offline").result).rejects.toMatchObject({ code: "offline" });
  });
});
