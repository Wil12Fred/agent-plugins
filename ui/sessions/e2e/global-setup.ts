import { start, stop } from "./harness";

export default async function globalSetup() {
  await start();
  return async () => {
    await stop();
  };
}
