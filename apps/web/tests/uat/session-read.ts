import { Page } from "@playwright/test";

// Deliver a real creation-time snapshot after the first message has rendered.
// An older session read must never erase the owner's message, answer or drafts.
export async function holdInitialSessionRead(page: Page) {
  const snapshots = new Map<string, unknown>();
  const pending: Promise<void>[] = [];
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const create = /\/api\/v1\/assistant\/(?:ask\/)?sessions$/;
  const read = /\/api\/v1\/assistant\/(?:ask\/)?sessions\/[^/]+$/;
  await page.route(create, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    const session = await response.json();
    snapshots.set(session.id, session);
    await route.fulfill({ response });
  });
  await page.route(read, (route) => {
    const id = new URL(route.request().url()).pathname.split("/").pop()!;
    if (route.request().method() !== "GET" || !snapshots.has(id)) return route.continue();
    const done = gate.then(() => route.fulfill({ json: snapshots.get(id) }));
    pending.push(done);
    return done;
  });
  return async () => {
    release();
    await Promise.all(pending);
    await page.unroute(create);
    await page.unroute(read);
    await page.waitForLoadState("networkidle");
  };
}
