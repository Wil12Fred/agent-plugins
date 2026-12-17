/* What was fetched, as an address the phone's picture view reads: in memory, never a file. */

export const FETCH_SOUND = false;

export async function keep(body: Blob): Promise<{ uri: string; release: () => void }> {
  const uri = await new Promise<string>((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(String(reader.result));
    reader.onerror = () => fail(reader.error);
    reader.readAsDataURL(body);
  });
  return { uri, release: () => {} };
}
