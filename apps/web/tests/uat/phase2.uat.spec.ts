/**
 * Finsight Phase 2 — automated browser UAT for statement imports (design §9, UAT-P2). Real UI, real worker,
 * isolated UAT stack. Documents are the committed synthetic fixtures (never real statements).
 */
import { expect, Page, test } from "@playwright/test";
import path from "node:path";

const PW = process.env.UAT_PASSWORD || "uat-password-12345";
const FIX = path.resolve(__dirname, "../../../api/tests/fixtures/statements");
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

async function uploadFile(file: string, account: string, password?: string) {
  await page.goto("/imports");
  await page.locator('input[type="file"]').setInputFiles(path.join(FIX, file));
  await choose("Account (optional)", account);
  if (password) {
    if (!(await page.getByLabel("PDF password").isVisible())) await page.getByRole("button", { name: "My PDF has a password" }).click();
    await page.getByLabel("PDF password").fill(password);
  }
  await page.getByRole("button", { name: "Upload", exact: true }).click();
}

async function choose(combo: string, text: string) {
  const sel = page.getByRole("combobox", { name: combo, exact: true });
  const value = await sel.locator("option", { hasText: text }).first().getAttribute("value");
  await sel.selectOption(value!);
}

function docRow(name: string) {
  return page.locator("li").filter({ hasText: name }).first();
}

async function decide(rowText: string, action: string, pick?: { label: string; option: string }) {
  await page.getByRole("button", { name: new RegExp(rowText) }).first().click();
  await page.getByRole("combobox", { name: "What is this row?" }).selectOption({ label: action });
  if (pick) await choose(pick.label, pick.option);
  await page.getByRole("button", { name: /^(Confirm|Save decision)$/ }).click();
  await expect(page.locator("li").filter({ hasText: rowText }).getByText("Needs decision")).toHaveCount(0);
}

test("UAT-P2-01 · sign in and create the accounts the statements belong to", async () => {
  test.setTimeout(150_000);
  // Phase 1 UAT-14 ends with the login locked (1 minute on the UAT stack): wait it out like a user would.
  for (let i = 0; i < 12; i++) {
    await page.goto("/login");
    await page.getByLabel("Password").fill(PW);
    await page.getByRole("button", { name: "Sign in" }).click();
    if (await page.waitForURL(/\/$/, { timeout: 5_000 }).then(() => true, () => false)) break;
    await page.waitForTimeout(8_000);
  }
  await expect(page).toHaveURL(/\/$/);
  ids.bank = (await apiPost("/accounts", { kind: "bank", nickname: "P2 Bank", masked_number: "1234", opening_balance: "4000.00", opening_date: "2026-09-30" })).id;
  ids.card = (await apiPost("/accounts", { kind: "credit_card", nickname: "P2 Card", masked_number: "5678", opening_balance: "1500.00", opening_date: "2026-09-25" })).id;
  ids.tng = (await apiPost("/accounts", { kind: "ewallet", nickname: "P2 TNG", opening_balance: "10.00", opening_date: "2026-09-30" })).id;
  ids.src = (await apiPost("/income-sources", { name: "P2 Acme", deposit_account_id: ids.bank })).id;
  await page.goto("/imports");
  await expect(page.getByRole("heading", { name: "Statements & imports" })).toBeVisible();
});

test("UAT-P2-02 · upload a bank PDF: read locally, reconciled, nothing posted yet", async () => {
  await uploadFile("reference_bank/oct_text.pdf", "P2 Bank");
  const row = docRow("oct_text.pdf");
  await expect(row.getByText("Ready to review")).toBeVisible({ timeout: 30_000 });
  await expect(row.getByText("PDF text")).toBeVisible();
  await row.getByRole("button", { name: "Review" }).click();
  await expect(page).toHaveURL(/\/imports\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  await expect(page.getByText("Reconciled", { exact: true })).toBeVisible();
  await expect(page.getByText("Not posted yet")).toBeVisible();
  await expect(page.getByText("Opening + movements = closing.")).toBeVisible();
  await expect(page.getByText("5 need your decision")).toBeVisible();
});

test("UAT-P2-03 · the page image highlights the selected row; transfers are never defaulted to spending", async () => {
  await page.getByRole("button", { name: /GRAB FOOD KL/ }).click();
  await expect(page.getByRole("img", { name: "Page 1" })).toBeVisible();
  await expect(page.locator("div.border-brand.absolute")).toBeVisible();
  await page.getByRole("button", { name: /TNG EWALLET RELOAD/ }).click();
  await expect(page.getByText("Looks like an eWallet reload — not spending.")).toBeVisible();
});

test("UAT-P2-03b · the owner checks rows beside the page and verifies the statement (G2 condition 2)", async () => {
  await page.getByRole("button", { name: /unchecked rows on page 1 match/ }).click();
  await expect(page.getByRole("button", { name: "Page 1: all rows checked" })).toBeVisible();
  await page.getByRole("button", { name: "Header matches the document" }).click();
  await page.getByRole("button", { name: "Mark statement as verified by me" }).click();
  await expect(page.getByText("Verified by you")).toBeVisible();
  await expect(page.getByText("Rows read correctly")).toBeVisible();
});

test("UAT-P2-04 · decide the transfer-like rows and post", async () => {
  await decide("PAYMENT TO AMEX CARD", "Credit card payment", { label: "Money went to", option: "P2 Card" });
  await decide("TNG EWALLET RELOAD", "eWallet reload", { label: "Money went to", option: "P2 TNG" });
  await decide("DUITNOW FROM BEN TAN", "Money from an unknown source (kept unresolved)");
  await decide("TRANSFER FROM FATHER", "Money from an unknown source (kept unresolved)");
  await page.getByRole("button", { name: /SALARY ACME/ }).click();
  await page.getByRole("combobox", { name: "What is this row?" }).selectOption({ label: "Salary" });
  await page.getByRole("combobox", { name: "Income source" }).selectOption({ label: "P2 Acme" });
  await page.getByLabel("Pay period from").fill("2026-09-01");
  await page.getByLabel("to", { exact: true }).fill("2026-09-30");
  await page.getByRole("button", { name: /^(Confirm|Save decision)$/ }).click();
  await expect(page.getByText(/need your decision/)).toHaveCount(0);
  await page.getByRole("button", { name: "Post statement" }).click();
  await expect(page.getByText("Posted", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Finsight agrees with the statement.", { exact: false })).toBeVisible();
});

test("UAT-P2-05 · the account balance equals the statement's closing balance", async () => {
  await page.goto(`/accounts/${ids.bank}`);
  await expect(page.getByText("RM7,681.42").first()).toBeVisible();
});

test("UAT-P2-06 · uploading the same file again is refused", async () => {
  await uploadFile("reference_bank/oct_text.pdf", "P2 Bank");
  await expect(page.getByText("This exact file was already uploaded.")).toBeVisible();
});

test("UAT-P2-07 · password-protected PDF: asked for the password, then read", async () => {
  await uploadFile("reference_bank/oct_encrypted.pdf", "P2 Bank");
  await expect(page.getByText("This PDF is password-protected. Enter its password.")).toBeVisible();
  await page.getByLabel("PDF password").fill("synthetic-pdf-pw");
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  const row = docRow("oct_encrypted.pdf");
  await expect(row.getByText("Password-protected")).toBeVisible({ timeout: 30_000 });
  await expect(row.getByText("Ready to review")).toBeVisible({ timeout: 30_000 });
  // same October rows as the posted statement → all flagged as already imported, nothing new to post
  await row.getByRole("button", { name: "Review" }).click();
  await expect(page).toHaveURL(/\/imports\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  await expect(page.getByText("10 already imported")).toBeVisible();
});

test("UAT-P2-08 · scanned card statement goes through local OCR and reconciles", async () => {
  await uploadFile("reference_card/oct_scan.pdf", "P2 Card");
  const row = docRow("oct_scan.pdf");
  await expect(row.getByText("Ready to review")).toBeVisible({ timeout: 90_000 });
  await expect(row.getByText("Local OCR")).toBeVisible();
  await row.getByRole("button", { name: "Review" }).click();
  await expect(page).toHaveURL(/\/imports\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  await expect(page.getByText("Reconciled", { exact: true })).toBeVisible();
  await expect(page.getByText(/5 printed subtotals match the rows/)).toBeVisible();
});

test("UAT-P2-09 · a changed layout is flagged and is not sent anywhere with AI off", async () => {
  await uploadFile("faults/bank_layout_drift.pdf", "P2 Bank");
  const row = docRow("bank_layout_drift.pdf");
  await expect(row.getByText("Layout may have changed")).toBeVisible({ timeout: 30_000 });
  await expect(row.getByRole("button", { name: /Send to Claude/ })).toHaveCount(0);
  await expect(row.getByText("Sent to Claude")).toHaveCount(0);
});

test("UAT-P2-10 · payslip PDF: read locally, adds up, linked to the September salary and posted", async () => {
  await page.goto("/imports");
  await page.locator('input[type="file"]').setInputFiles(path.resolve(FIX, "../payslips/sep.pdf"));
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  const row = docRow("sep.pdf");
  await expect(row.getByText("Ready to review")).toBeVisible({ timeout: 30_000 });
  await row.getByRole("button", { name: "Review payslip" }).click();
  await expect(page).toHaveURL(/\/imports\/payslips\/[0-9a-f-]{36}$/, { timeout: 60_000 });
  await expect(page.getByText("Gross − deductions = 5225.35; payslip says net 5225.35.")).toBeVisible();
  await choose("Income source", "P2 Acme");
  await expect(page.getByText("Adds up")).toBeVisible();
  await page.getByRole("button", { name: "Post payslip" }).click();
  await expect(page.getByText("Posted", { exact: true })).toBeVisible();
});
