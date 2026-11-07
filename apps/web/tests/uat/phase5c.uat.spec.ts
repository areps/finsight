/**
 * Finsight Phase 5c — automated browser UAT for Ask Your Money. The UAT stack uses an offline scripted provider
 * (localhost only): nothing reaches Anthropic. Checks consent gating, local document analysis and the separated
 * answer blocks.
 */
import { expect, Page, test } from "@playwright/test";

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

async function api(method: "PATCH", p: string, body: unknown) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "finsight_csrf")?.value ?? "";
  const r = await page.request.fetch(`/api/v1${p}`, { method, data: body, headers: { "x-csrf-token": csrf, origin: ORIGIN } });
  expect(r.ok(), await r.text()).toBeTruthy();
}

test("UAT-P5C-01 · without permission Claude gets no figures and asks for them", async () => {
  test.setTimeout(180_000);
  for (let i = 0; i < 12; i++) {
    await page.goto("/login");
    await page.getByLabel("Password").fill(PW);
    await page.getByRole("button", { name: "Sign in" }).click();
    if (await page.waitForURL(/\/$/, { timeout: 5_000 }).then(() => true, () => false)) break;
    await page.waitForTimeout(8_000);
  }
  await api("PATCH", "/settings", { ai_enabled: true });
  await page.goto("/ask");
  await page.waitForLoadState("networkidle");
  await expect(page.getByText("Nothing shared")).toBeVisible();
  await page.getByLabel("Question").fill("uat ask balance");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByText("Claude asked for:", { exact: false })).toBeVisible();
});

test("UAT-P5C-02 · after allowing balances the answer separates Finsight facts from Claude's interpretation", async () => {
  await page.getByLabel("Balances, net worth and spendable cash").click();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Shared", { exact: true })).toBeVisible();
  await page.getByLabel("Question").fill("uat ask balance again");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByText("From your records (Finsight)").last()).toBeVisible();
  await expect(page.getByText("Claude's interpretation").last()).toBeVisible();
  // the last answer's "What was shared" log records that balances were sent under the consent just given
  await expect(page.locator("details").last()).toContainText("records: get_position");
});

test("UAT-P5C-03 · an attached CSV is read locally; its findings are labelled not verified", async () => {
  await page.getByLabel("Attach file").setInputFiles({
    name: "uat-statement.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Date,Description,Debit,Credit,Balance\n01/10/2026,Opening,,,1000.00\n02/10/2026,SYNTH CAFE,12.50,,987.50\n"),
  });
  await expect(page.getByText("d1 · uat-statement.csv")).toBeVisible();
  const figures = page.getByLabel("Let Claude read its figures / rows");
  await figures.click(); // the tick is set once the server has recorded the consent
  await expect(figures).toBeChecked();
  await page.getByLabel("Question").fill("uat ask document");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByText("From your documents — not verified").last()).toBeVisible();
  await api("PATCH", "/settings", { ai_enabled: false });
});
