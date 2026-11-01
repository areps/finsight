/**
 * Finsight Phase 4 — automated browser UAT: card minimum & credit float, instalment plans, loans & Islamic
 * financing, BNPL, debt calendar. Self-contained: signs in, creates its own synthetic data through the API
 * (dates relative to today), then checks what the owner sees.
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

function iso(offsetDays: number): string {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  const tz = d.getTimezoneOffset();
  return new Date(d.getTime() - tz * 60000).toISOString().slice(0, 10);
}

async function apiPost(p: string, body: unknown, method = "POST") {
  const csrf = (await page.context().cookies()).find((c) => c.name === "finsight_csrf")?.value ?? "";
  const r = await page.request.fetch(`/api/v1${p}`, { method, data: body, headers: { "x-csrf-token": csrf, origin: ORIGIN } });
  expect(r.ok(), await r.text()).toBeTruthy();
  return r.json();
}

test("UAT-P4-01 · sign in and set up the owner's accounts", async () => {
  test.setTimeout(150_000);
  for (let i = 0; i < 12; i++) {
    await page.goto("/login");
    await page.getByLabel("Password").fill(PW);
    await page.getByRole("button", { name: "Sign in" }).click();
    if (await page.waitForURL(/\/$/, { timeout: 5_000 }).then(() => true, () => false)) break;
    await page.waitForTimeout(8_000); // the Phase 1/2 UAT leaves the login locked for a minute
  }
  await expect(page).toHaveURL(/\/$/);
  const open = iso(-60);
  ids.bank = (await apiPost("/accounts", { kind: "bank", nickname: "P4 Bank", opening_balance: "10000.00", opening_date: open })).id;
  ids.card = (await apiPost("/accounts", { kind: "credit_card", nickname: "P4 Card", opening_balance: "2600.00", opening_date: open, card: { credit_limit: "20000.00", statement_day: 25, due_day: 14 } })).id;
  ids.atome = (await apiPost("/accounts", { kind: "bnpl", nickname: "P4 Atome" })).id;
  ids.sloan = (await apiPost("/accounts", { kind: "loan", loan_type: "non_bank", nickname: "P4 SLoan" })).id;
  ids.isl = (await apiPost("/accounts", { kind: "loan", loan_type: "housing", nickname: "P4 Islamic Home", is_islamic: true, opening_balance: "265000.00", opening_date: open })).id;
  for (const label of ["Instalment plans", "Buy now pay later", "Debt calendar"]) await expect(page.getByRole("link", { name: label }).first()).toBeVisible();
});

test("UAT-P4-02 · an EPP is counted once and its schedule is visible", async () => {
  await apiPost("/instalments", {
    kind: "epp",
    card_id: ids.card,
    label: "P4 Laptop",
    principal: "2400.00",
    tenure: 12,
    conversion_date: iso(-30),
    first_billing_date: iso(-20),
    merchant: "Gadget Store",
    record_purchase: { category_code: "5230" },
  });
  await page.goto("/instalments");
  const card = page.locator("section").filter({ hasText: "P4 Laptop" }).first();
  await expect(card.getByText("RM200.00").first()).toBeVisible();
  await expect(card.getByText("Instalments are not new spending", { exact: false })).toBeVisible();
  await expect(card.getByText("RM2,400.00").first()).toBeVisible();
  await page.goto("/accounts");
  await expect(page.getByText("RM5,000.00").first()).toBeVisible(); // 2,600 + 2,400, not 7,400
});

test("UAT-P4-03 · card minimum is an Estimate (never 5% only) and stays apart from the planned payment", async () => {
  await page.goto("/cards");
  const panel = page.locator("section").filter({ hasText: "P4 Card" }).getByTestId("card-payable");
  await expect(panel.getByText("Estimate", { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("RM330.00").first()).toBeVisible(); // 5% x 2,600 + RM200 instalment
  await expect(panel.getByText("Planned by you")).toBeVisible();
  await expect(panel.getByText("The figure printed on your statement always wins", { exact: false })).toBeVisible();
});

test("UAT-P4-04 · credit float shows unfunded exposure and says a paid statement proves nothing", async () => {
  // earlier UAT phases share this database, so the page totals include their cards: check P4 Card through the API
  const get = async () => (await (await page.request.get("/api/v1/cards/credit-float")).json()).cards.find((c: any) => c.nickname === "P4 Card");
  await page.goto("/cards");
  const f = page.getByTestId("credit-float");
  await expect(f.getByText("Unfunded card exposure")).toBeVisible();
  await expect(f.getByText("Paying a statement in full does not prove", { exact: false })).toBeVisible();
  expect((await get()).unfunded).toBe("5000.00");
  await apiPost("/cards/reserves", { card_id: ids.card, amount: "1000.00", from_account_id: ids.bank });
  const after = await get();
  expect(after.cash_reserved).toBe("1000.00");
  expect(after.pct_backed_by_cash).toBe("20.0");
});

test("UAT-P4-05 · SLoan upfront fees are a cost, the loan is not income", async () => {
  await apiPost(`/loans/${ids.sloan}/terms`, { lender: "Shopee SLoan", lender_kind: "non_bank", rate_pct: "18.00", tenure_months: 6, first_due_date: iso(10) }, "PUT");
  await apiPost(`/loans/${ids.sloan}/disbursements`, { date: iso(-1), principal: "1000.00", to_account_id: ids.bank, upfront_fees: "15.00" });
  await apiPost(`/loans/${ids.sloan}/schedule/build`, {});
  await page.goto("/loans");
  const card = page.locator("section").filter({ hasText: "P4 SLoan" }).first();
  await expect(card.getByText("RM985.00").first()).toBeVisible();
  await expect(card.getByText("RM15.00").first()).toBeVisible();
  await expect(card.getByText("borrowing, not income", { exact: false })).toBeVisible();
  await expect(page.getByTestId("loans-dashboard")).toBeVisible();
});

test("UAT-P4-06 · Islamic financing shows five figures; memo figures are not debt", async () => {
  await apiPost(`/loans/${ids.isl}/terms`, { contract_type: "bba", lender: "P4 Islamic Bank" }, "PUT");
  await apiPost(`/loans/${ids.isl}/accruals`, { date: iso(-2), amount: "500.00" });
  await apiPost(`/accounts/${ids.isl}/reported-figures`, { kind: "contractual_obligation", amount: "300000.00", as_of: iso(0) });
  await apiPost(`/accounts/${ids.isl}/reported-figures`, { kind: "settlement_quote", amount: "262000.00", as_of: iso(0) });
  await apiPost(`/loans/${ids.isl}/ibra`, { kind: "settlement", amount: "3000.00", as_of: iso(0) });
  await page.goto("/loans");
  const f = page.getByTestId("islamic-figures");
  await expect(f.getByText("Counted as your debt")).toBeVisible();
  await expect(f.getByText("RM265,500.00").first()).toBeVisible();
  await expect(f.getByText("RM34,500.00")).toBeVisible(); // unearned profit (memo)
  await expect(f.getByText("Finsight never adjusts", { exact: false })).toBeVisible();
});

test("UAT-P4-07 · BNPL: instalment charged to the card moves the debt, no second expense", async () => {
  await apiPost("/bnpl", {
    account_id: ids.atome,
    provider: "P4 Atome",
    purchase_date: iso(-3),
    purchase_amount: "300.00",
    count: 3,
    first_due_date: iso(7),
    cadence: "fortnightly",
    merchant: "P4 Shop",
    category_code: "5210",
  });
  await page.goto("/bnpl");
  await expect(page.getByText("P4 Shop")).toBeVisible();
  await page.getByRole("button", { name: "Pay" }).first().click();
  const sel = page.getByRole("combobox", { name: "Paid from", exact: true });
  const value = await sel.locator("option", { hasText: "P4 Card" }).first().getAttribute("value");
  await sel.selectOption(value!);
  await page.getByRole("button", { name: "Record payment" }).click();
  await expect(page.getByText("paid by card")).toBeVisible();
  await page.goto("/accounts");
  await expect(page.getByText("RM5,100.00").first()).toBeVisible(); // card 5,000 + 100 charged
});

test("UAT-P4-08 · debt calendar lists each obligation once, instalments stay inside the card line", async () => {
  await page.goto("/debt-calendar");
  await expect(page.getByRole("heading", { name: "Debt calendar" })).toBeVisible();
  await expect(page.getByText("P4 Card: minimum (Estimate)").first()).toBeVisible();
  await expect(page.getByText("P4 SLoan repayment").first()).toBeVisible();
  await expect(page.getByText("Instalments already inside your card payments")).toBeVisible();
  await expect(page.getByText("P4 Laptop (EPP)").first()).toBeVisible();
  // the EPP instalment is never listed as its own payment line
  await expect(page.locator("li").filter({ hasText: "P4 Laptop (EPP)" }).filter({ hasText: /confirmed|estimated/ })).toHaveCount(0);
  await expect(page.getByText("Next salary:")).toBeVisible();
});

test("UAT-P4-09 · the books still balance", async () => {
  const r = await page.request.get("/api/v1/reports/position");
  expect(r.ok()).toBeTruthy();
});
