/* What was fetched, as an address a browser's <img> and <audio> read. They send no headers
 * themselves, so a recording that needs them is fetched too. */

export const FETCH_SOUND = true;

export async function keep(body: Blob): Promise<{ uri: string; release: () => void }> {
  const uri = URL.createObjectURL(body);
  return { uri, release: () => URL.revokeObjectURL(uri) };
}
