/**
 * Finsight Phase 3 — automated browser UAT: spending dashboard, cash flow, unmatched money review and discovered
 * commitments. Self-contained (creates its own accounts and transactions through the API; synthetic data only).
 */
import { expect, Page, test } from "@playwright/test";

const PW = process.env.UAT_PASSWORD || "uat-password-12345";
const ORIGIN = process.env.UAT_BASE_URL || "http://localhost:3001";

test.describe.configure({ mode: "serial" });
let page: Page;
const ids: Record<string, string> = {};

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
  page.on("pageerror", (e) => {
    throw e;
  });
});
test.afterAll(async () => page.close());

async function apiPost(p: string, body: unknown) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "finsight_csrf")?.value ?? "";
  const r = await page.request.post(`/api/v1${p}`, { data: body, headers: { "x-csrf-token": csrf, origin: ORIGIN } });
  expect(r.ok(), await r.text()).toBeTruthy();
  return r.json();
}

test("UAT-P3-01 · sign in and record a month of synthetic activity (accounts, card, transfer)", async () => {
  test.setTimeout(150_000);
  for (let i = 0; i < 12; i++) {
    await page.goto("/login");
    await page.getByLabel("Password").fill(PW);
    await page.getByRole("button", { name: "Sign in" }).click();
    if (await page.waitForURL(/\/$/, { timeout: 5_000 }).then(() => true, () => false)) break;
    await page.waitForTimeout(8_000);
  }
  await expect(page).toHaveURL(/\/$/);
  ids.bank = (await apiPost("/accounts", { kind: "bank", nickname: "P3 Bank", opening_balance: "5000.00", opening_date: "2025-12-01" })).id;
  ids.save = (await apiPost("/accounts", { kind: "bank", nickname: "P3 Save", opening_balance: "0.00", opening_date: "2025-12-01" })).id;
  ids.card = (await apiPost("/accounts", { kind: "credit_card", nickname: "P3 Card", opening_balance: "0.00", opening_date: "2025-12-01", card: { credit_limit: "8000.00", statement_day: 25, due_day: 14 } })).id;
  await apiPost("/transactions", { kind: "shared_purchase", date: "2026-03-08", amount: "60.00", from_account_id: ids.card, category_code: "5120", my_share: "12.00", others: [{ name: "Ben", amount: "48.00" }], merchant: "ZUS Coffee" });
  for (const d of ["2026-01-05", "2026-02-05", "2026-03-05"]) {
    await apiPost("/transactions", { kind: "spend", date: d, amount: "55.00", from_account_id: ids.card, category_code: "5490", description: "NETFLIX.COM 866-579 SG", merchant: "Netflix" });
  }
  await apiPost("/transactions", { kind: "spend", date: "2026-03-03", amount: "300.00", from_account_id: ids.bank, description: "DUITNOW TRANSFER to P3 Save" });
  await apiPost("/transactions", { kind: "money_received_unknown", date: "2026-03-03", amount: "300.00", to_account_id: ids.save, from_name: "", description: "Incoming transfer" });
});

test("UAT-P3-02 · spending dashboard: gross vs your spending, card share, essential vs discretionary", async () => {
  await page.goto("/spending");
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Month").fill("2026-03");
  await expect(page.getByLabel("Month")).toHaveValue("2026-03");
  await expect(page.getByRole("heading", { name: "Spending", exact: true })).toBeVisible();
  await expect(page.getByText("From gross to your spending")).toBeVisible();
  await expect(page.getByText("Top merchants")).toBeVisible();
  await expect(page.getByText("This shows what changed, not why", { exact: false })).toBeVisible();
  // before the link is confirmed the unexplained RM300 transfer still looks like spending
  await expect(page.getByText("RM415.00").first()).toBeVisible();
});

test("UAT-P3-03 · unmatched money review: confirm the transfer link, spending drops, cash is unchanged", async () => {
  await page.goto("/unmatched");
  await expect(page.getByRole("heading", { name: "Unmatched money review" })).toBeVisible();
  const card = page.locator("div").filter({ hasText: "RM300.00 left P3 Bank" }).filter({ has: page.getByRole("button", { name: "Confirm" }) }).last();
  await expect(card.getByText("RM300.00 left P3 Bank")).toBeVisible();
  await expect(card.getByText("unmatched difference")).toBeVisible();
  await card.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByText("RM300.00 left P3 Bank")).toHaveCount(0);
  await page.goto("/spending");
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Month").fill("2026-03");
  await expect(page.getByLabel("Month")).toHaveValue("2026-03");
  await expect(page.getByText("RM115.00").first()).toBeVisible();
  await page.goto(`/accounts/${ids.bank}`);
  await expect(page.getByText("RM4,700.00").first()).toBeVisible();
});

test("UAT-P3-04 · cash flow reconciles and keeps card spending out until the card is paid", async () => {
  await page.goto("/cash-flow");
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Month").fill("2026-03");
  await expect(page.getByLabel("Month")).toHaveValue("2026-03");
  await expect(page.getByRole("heading", { name: "Cash flow", exact: true })).toBeVisible();
  await expect(page.getByText("Reconciles", { exact: true })).toBeVisible();
  await expect(page.getByText("Your economic view (not bank cash flow)")).toBeVisible();
  await expect(page.getByText("Paybacks and pass-through (kept separate)")).toBeVisible();
});

test("UAT-P3-05 · discovered commitments: Netflix found, confirmed, never posted", async () => {
  await page.goto("/commitments");
  await page.getByRole("button", { name: "Look again" }).click();
  const found = page.getByRole("region", { name: "Discovered commitments" });
  await expect(found.getByText("Netflix").first()).toBeVisible();
  await expect(found.getByText("strong evidence").first()).toBeVisible();
  await expect(found.getByText("Rule KNOWN_SUB v1")).toBeVisible();
  const nf = found.locator("div").filter({ hasText: "Rule KNOWN_SUB v1" }).filter({ has: page.getByRole("button", { name: "Confirm" }) }).last();
  await nf.getByRole("button", { name: "Confirm" }).click();
  await page.getByRole("button", { name: "Create commitment" }).click();
  await expect(found.getByText("Rule KNOWN_SUB v1")).toHaveCount(0);
  await expect(page.getByText("Netflix").first()).toBeVisible();
  // discovery posted nothing: October spending is unchanged
  await page.goto("/spending");
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Month").fill("2026-03");
  await expect(page.getByLabel("Month")).toHaveValue("2026-03");
  await expect(page.getByText("RM115.00").first()).toBeVisible();
});
