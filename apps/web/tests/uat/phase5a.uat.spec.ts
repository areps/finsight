/**
 * Finsight Phase 5a — automated browser UAT: forecast, until payday, "can I afford this?", buffer, health and
 * the salary dashboard. Self-contained (creates its own synthetic salary history via the API).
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

async function api(method: "POST" | "PATCH", p: string, body: unknown) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "finsight_csrf")?.value ?? "";
  const r = await page.request.fetch(`/api/v1${p}`, { method, data: body, headers: { "x-csrf-token": csrf, origin: ORIGIN } });
  expect(r.ok(), await r.text()).toBeTruthy();
  return r.json();
}

const iso = (d: Date) => d.toISOString().slice(0, 10);

test("UAT-P5A-01 · sign in and record three months of salary received (synthetic)", async () => {
  test.setTimeout(150_000);
  for (let i = 0; i < 12; i++) {
    await page.goto("/login");
    await page.getByLabel("Password").fill(PW);
    await page.getByRole("button", { name: "Sign in" }).click();
    if (await page.waitForURL(/\/$/, { timeout: 5_000 }).then(() => true, () => false)) break;
    await page.waitForTimeout(8_000);
  }
  await expect(page).toHaveURL(/\/$/);
  const bank = (await api("POST", "/accounts", { kind: "bank", nickname: "P5 Bank", opening_balance: "6000.00", opening_date: "2025-01-01" })).id;
  const src = (await api("POST", "/income-sources", { name: "P5 Employer", deposit_account_id: bank, payday_day: 25 })).id;
  const now = new Date();
  for (let k = 3; k >= 1; k--) {
    const start = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - k, 1));
    const end = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - k, 28));
    await api("POST", "/income-records", {
      income_source_id: src,
      pay_period_start: iso(start),
      pay_period_end: iso(end),
      deposit: { account_id: bank, date: iso(new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - k, 25))), amount: "4200.00" },
    });
  }
});

test("UAT-P5A-02 · buffer is RM500 by default and can be changed in Settings", async () => {
  await page.goto("/settings");
  await page.waitForLoadState("networkidle");
  await expect(page.getByLabel("Cash buffer")).toHaveValue("500.00");
  await page.getByLabel("Cash buffer").fill("300");
  await page.getByRole("button", { name: "Save" }).first().click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await expect(page.getByLabel("Cash buffer")).toHaveValue("300.00");
});

test("UAT-P5A-03 · forecast shows both lines, labels and safe-to-spend until payday", async () => {
  await page.goto("/forecast");
  await page.waitForLoadState("networkidle");
  await expect(page.getByText("Safe to spend per day")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Committed only").first()).toBeVisible();
  await expect(page.getByText("With estimates").first()).toBeVisible();
  await expect(page.getByText("Projected income").first()).toBeVisible(); // salary is labelled as projected
  await expect(page.getByText("Every figure here is a projection", { exact: false })).toBeVisible();
});

test("UAT-P5A-04 · can I afford this? shows the effect and a non-guaranteed verdict", async () => {
  await page.getByLabel("Amount").fill("250");
  await page.getByRole("button", { name: "Check" }).click();
  await expect(page.getByText(/^(Fits|Tight|Doesn't fit):/)).toBeVisible();
  await expect(page.getByText("Lowest balance (committed)")).toBeVisible();
  await expect(page.getByText("A projection, not a guarantee", { exact: false }).last()).toBeVisible();
});

test("UAT-P5A-05 · home screen: until payday and health; income: salary dashboard", async () => {
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  await expect(page.getByText("safe to spend", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("Liquid net position")).toBeVisible();
  await page.goto("/income");
  await expect(page.getByText("Salary dashboard")).toBeVisible();
  await expect(page.getByText("P5 Employer").first()).toBeVisible();
  await api("PATCH", "/settings", { forecast_buffer: "500.00" });
});
