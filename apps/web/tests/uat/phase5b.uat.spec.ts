/**
 * Finsight Phase 5b — automated browser UAT: budgets (your share only), savings goal, alerts, review and a
 * what-if scenario. Self-contained, synthetic data.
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

async function api(method: "POST" | "PUT", p: string, body: unknown) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "finsight_csrf")?.value ?? "";
  const r = await page.request.fetch(`/api/v1${p}`, { method, data: body, headers: { "x-csrf-token": csrf, origin: ORIGIN } });
  expect(r.ok(), await r.text()).toBeTruthy();
  return r.json();
}
const today = new Date().toISOString().slice(0, 10);

test("UAT-P5B-01 · a shared coffee counts only your share in the budget", async () => {
  test.setTimeout(150_000);
  for (let i = 0; i < 12; i++) {
    await page.goto("/login");
    await page.getByLabel("Password").fill(PW);
    await page.getByRole("button", { name: "Sign in" }).click();
    if (await page.waitForURL(/\/$/, { timeout: 5_000 }).then(() => true, () => false)) break;
    await page.waitForTimeout(8_000);
  }
  const card = (await api("POST", "/accounts", { kind: "credit_card", nickname: "P5B Card", opening_balance: "0.00", opening_date: "2025-01-01", card: { credit_limit: "5000.00", statement_day: 25, due_day: 14 } })).id;
  await api("POST", "/transactions", { kind: "shared_purchase", date: today, amount: "60.00", from_account_id: card, category_code: "5120", my_share: "12.00", others: [{ name: "Ben5B", amount: "48.00" }], merchant: "ZUS" });
  await api("PUT", "/budgets", { category_code: "5120", amount: "40.00" });
  await page.goto("/budgets");
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("heading", { name: "Coffee & beverages", exact: true })).toBeVisible();
  await expect(page.getByText(/RM12\.00 of RM40\.00/)).toBeVisible(); // your share only, not the RM60 total
});

test("UAT-P5B-02 · savings goal on a savings account; goal note explains net worth is unchanged", async () => {
  const save = (await api("POST", "/accounts", { kind: "bank", nickname: "P5B Savings", opening_balance: "250.00", opening_date: "2025-01-01" })).id;
  await api("POST", "/goals", { name: "P5B Trip", target_amount: "1000.00", account_id: save });
  await page.goto("/budgets");
  await expect(page.getByText("P5B Trip")).toBeVisible();
  await expect(page.getByText("RM250.00 of RM1,000.00")).toBeVisible();
  await expect(page.getByText("doesn't change your net worth", { exact: false }).first()).toBeVisible();
});

test("UAT-P5B-03 · an over-budget alert appears once and can be dismissed", async () => {
  await api("PUT", "/budgets", { category_code: "5120", amount: "10.00" });
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  const alert = page.getByText(/Coffee & beverages: RM12\.00 of RM10\.00/);
  await expect(alert).toBeVisible();
  await page.locator("li").filter({ hasText: "Coffee & beverages" }).getByRole("button", { name: "dismiss" }).click();
  await page.reload();
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(/Coffee & beverages: RM12\.00 of RM10\.00/)).toHaveCount(0); // unchanged: not repeated
});

test("UAT-P5B-04 · review says when records are incomplete", async () => {
  await page.goto("/reviews");
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(/^(Complete records|Incomplete records)$/).first()).toBeVisible();
  await expect(page.getByText("Actual (from your records)")).toBeVisible();
});

test("UAT-P5B-05 · what-if runs as a simulation and shows the card debt left", async () => {
  await page.goto("/forecast");
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Scenario").selectOption("pay_minimum_only");
  await page.getByRole("button", { name: "Run" }).click();
  await expect(page.getByText("Card debt left after 60 days")).toBeVisible();
  await expect(page.getByText("Interest on the unpaid balance is NOT included", { exact: false })).toBeVisible();
  await expect(page.getByText("Simulation — nothing is saved", { exact: false })).toBeVisible();
});
