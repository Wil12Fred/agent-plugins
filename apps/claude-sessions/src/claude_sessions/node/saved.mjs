// One thing done to a saved session, by the vendor's SDK: `node saved.mjs <verb> <session id> [<name>]`.
// Prints one JSON line: {"ok": true, "result"?} or {"ok": false, "error", "missing"?}.
const VERBS = {
  archive: "archiveSession",
  unarchive: "unarchiveSession",
  delete: "deleteSession",
  messages: "getSessionMessages",
  rename: "renameSession",
};
const [, , verb, id, ...rest] = process.argv;

async function main() {
  if (!Object.hasOwn(VERBS, verb)) return { ok: false, error: `no verb ${verb}` };
  let sdk;
  try {
    sdk = await import("@anthropic-ai/claude-agent-sdk");
  } catch (error) {
    if (error.code !== "ERR_MODULE_NOT_FOUND") throw error;
    return { ok: false, missing: true, error: "the Claude Agent SDK is not installed" };
  }
  return { ok: true, result: await sdk[VERBS[verb]](id, ...rest) };
}

const answer = await main().catch((error) => ({ ok: false, error: String(error.message ?? error) }));
console.log(JSON.stringify(answer));
