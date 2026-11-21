/**
 * Finsight Phase 4.5 (CR-009) — automated browser UAT for the assistant. The UAT stack runs an offline scripted
 * provider (FINSIGHT_AI_FAKE_PROVIDER, localhost only): fixed phrases → fixed drafts. No network, no real Claude.
 */
import { expect, Page, test } from "@playwright/test";
import { holdInitialSessionRead } from "./session-read";

const PW = process.env.UAT_PASSWORD || "uat-password-12345";
const ORIGIN = process.env.UAT_BASE_URL || "http://localhost:3001";

test.describe.configure({ mode: "serial" });
let page: Page;

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
  page.on("pageerror", (e) => {
    throw e;
  });
});
test.afterAll(async () => page.close());

async function api(method: "PATCH" | "POST", p: string, body: unknown) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "finsight_csrf")?.value ?? "";
  const r = await page.request.fetch(`/api/v1${p}`, { method, data: body, headers: { "x-csrf-token": csrf, origin: ORIGIN } });
  expect(r.ok(), await r.text()).toBeTruthy();
  return r.json();
}

test("UAT-P45-01 · with AI off the assistant says so and sends nothing", async () => {
  test.setTimeout(150_000);
  for (let i = 0; i < 12; i++) {
    await page.goto("/login");
    await page.getByLabel("Password").fill(PW);
    await page.getByRole("button", { name: "Sign in" }).click();
    if (await page.waitForURL(/\/$/, { timeout: 5_000 }).then(() => true, () => false)) break;
    await page.waitForTimeout(8_000);
  }
  await expect(page).toHaveURL(/\/$/);
  await api("PATCH", "/settings", { ai_enabled: false });
  await page.goto("/assistant");
  await expect(page.getByText("The assistant needs AI, which is off", { exact: false })).toBeVisible();
  await expect(page.getByLabel("Message")).toBeDisabled();
});

test("UAT-P45-02 · setup by chat: drafts appear, nothing saved until confirmed, Confirm all for setup cards", async () => {
  await api("PATCH", "/settings", { ai_enabled: true });
  await page.goto("/assistant");
  await page.waitForLoadState("networkidle");
  const releaseRead = await holdInitialSessionRead(page);
  await page.getByLabel("Message").fill("uat assistant setup");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("New account · a1")).toBeVisible({ timeout: 30_000 });
  await releaseRead();
  await expect(page.getByText("New account · a1")).toBeVisible();
  await expect(page.getByText("New account · a2")).toBeVisible();
  await expect(page.getByText("Draft — not saved").first()).toBeVisible();
  await page.getByRole("button", { name: "Confirm all 2 ready setup cards" }).click();
  await expect(page.getByText("Confirmed 2 setup card(s).", { exact: false })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "uat assistant setup", exact: true }).click();
  await expect(page.getByText("New account · a1")).toBeVisible();
  await expect(page.getByText("Saved through the normal Finsight rules.").first()).toBeVisible();
});

test("UAT-P45-03 · card-style reload by chat: preview shows RM0 personal expense, confirm once", async () => {
  await page.getByLabel("Message").fill("uat assistant reload");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("eWallet reload · t1")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Your personal expense")).toBeVisible();
  await expect(page.getByText("Your personal expense").locator("..")).toContainText("RM0.00");
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText("Saved through the normal Finsight rules.").last()).toBeVisible();
  const accts = await (await page.request.get("/api/v1/accounts")).json();
  expect(accts.filter((a: any) => a.nickname === "UAT Chat Bank").length).toBe(1);
  await api("PATCH", "/settings", { ai_enabled: false });
});
