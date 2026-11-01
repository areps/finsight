/**
 * Finsight Phase 1 — automated UAT (G3). Drives the real UI on an isolated UAT stack and asserts what a user
 * sees. Steps follow docs/qa/phase-1-test-plan.md §6; expected figures follow the approved worked examples.
 */
import { expect, Page, test } from "@playwright/test";

const PW = process.env.UAT_PASSWORD || "uat-password-12345";
// All UAT activity happens in the previous calendar month so every entry is in the past whatever day the
// suite runs (balances are "as of today"; future-dated entries are correctly excluded).
const now = new Date();
const base = new Date(now.getFullYear(), now.getMonth() - 1, 1);
const ym = `${base.getFullYear()}-${String(base.getMonth() + 1).padStart(2, "0")}`;
const d = (day: number) => `${ym}-${String(day).padStart(2, "0")}`;
const next = new Date(base.getFullYear(), base.getMonth() + 1, 14);
const nextDue = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, "0")}-14`;

test.describe.configure({ mode: "serial" });
let page: Page;

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
  page.on("pageerror", (e) => {
    throw e;
  });
});
test.afterAll(async () => page.close());

async function stat(label: string) {
  return page.locator("div.rounded-xl").filter({ has: page.getByText(label, { exact: true }) }).locator(".text-2xl").first();
}
async function tile(label: string) {
  return page.locator("div.rounded-lg").filter({ has: page.getByText(label, { exact: true }) }).locator(".num").first();
}
async function saveTx() {
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page).toHaveURL(/\/transactions\?saved=1/);
}
async function newTx(choice: string) {
  await page.goto("/transactions/new");
  await page.getByRole("button", { name: new RegExp(`^${choice}`) }).click();
}
const dialog = () => page.locator("dialog[open]");

test("UAT-01 · password gate: protected pages redirect to login; correct password signs in", async () => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  const r = await page.request.get("/api/v1/accounts");
  expect(r.status()).toBe(401);
  await page.getByLabel("Password").fill(PW);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByText("Finish setting up Finsight")).toBeVisible();
});

test("UAT-02 · guided setup: bank, eWallet, card, salary source, first salary", async () => {
  await page.goto("/setup");
  const add = async (kind: string, name: string, balance?: string, extra?: () => Promise<void>) => {
    await page.getByRole("combobox", { name: "Type", exact: true }).selectOption(kind);
    await page.getByLabel("Name", { exact: true }).fill(name);
    if (extra) await extra();
    if (balance) {
      await page.getByLabel(/Current balance|Amount owed today/).fill(balance);
      await page.getByLabel("As of").fill(d(1));
    }
    await page.getByRole("button", { name: "Add account" }).click();
    await expect(page.getByRole("listitem").filter({ hasText: name })).toBeVisible();
    await expect(page.getByLabel("Name", { exact: true })).toHaveValue("");
  };
  await add("bank", "Maybank Savings", "2000.00");
  await add("ewallet", "Touch 'n Go");
  await expect(page.getByRole("listitem").filter({ hasText: "Touch 'n Go" })).toContainText("RM0.00");
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Credit cards", level: 2 })).toBeVisible();
  await add("credit_card", "Maybank AMEX", "1000.00", async () => {
    await page.getByLabel("Credit limit").fill("10000.00");
    await page.getByLabel("Statement day").fill("25");
    await page.getByLabel("Due day").fill("14");
  });
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Your salary", level: 2 })).toBeVisible();
  await page.getByLabel("Employer").fill("Acme Sdn Bhd");
  await page.getByRole("combobox", { name: "Paid into", exact: true }).selectOption({ label: "Maybank Savings" });
  await page.getByLabel("Payday (optional)").fill("25");
  await page.getByRole("button", { name: "Add salary source" }).click();
  await expect(page.getByText("Salary source added.")).toBeVisible();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.getByRole("heading", { name: "First salary", level: 2 })).toBeVisible();
  await page.getByLabel("Amount received").fill("4295.35");
  await page.getByLabel("Received on").fill(d(25));
  await page.getByRole("combobox", { name: "Into", exact: true }).selectOption({ label: "Maybank Savings" });
  await page.getByRole("button", { name: "Record salary" }).click();
  await expect(page.getByText("Salary recorded.")).toBeVisible();
  await page.getByRole("button", { name: "Finish", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(await stat("Cash & bank")).toHaveText("RM6,295.35");
});

test("UAT-03 · TNG top-up from AMEX is not spending; parking is", async () => {
  await newTx("I topped up an eWallet");
  await page.getByLabel("Date").fill(d(3));
  await page.getByLabel("Amount").fill("200.00");
  await page.getByRole("combobox", { name: "Topped up from", exact: true }).selectOption({ label: "Maybank AMEX · Credit card" });
  await page.getByRole("combobox", { name: "eWallet", exact: true }).selectOption({ label: "Touch 'n Go · eWallet" });
  await expect(page.getByText("Your spending: RM0.00.")).toBeVisible();
  await saveTx();
  await newTx("I spent money");
  await page.getByLabel("Date").fill(d(4));
  await page.getByLabel("Amount").fill("8.00");
  await page.getByRole("combobox", { name: "Paid with", exact: true }).selectOption({ label: "Touch 'n Go · eWallet" });
  await page.getByRole("combobox", { name: "Category", exact: true }).selectOption({ label: "Parking" });
  await page.getByLabel("Note (optional)").fill("Parking");
  await saveTx();
});

test("UAT-04 · ZUS split RM60 on AMEX (my share RM12) and Ben pays back RM18", async () => {
  await newTx("I paid for others");
  await page.getByLabel("Date").fill(d(8));
  await page.getByLabel("Total paid").fill("60.00");
  await page.getByRole("combobox", { name: "Paid with", exact: true }).selectOption({ label: "Maybank AMEX · Credit card" });
  await page.getByRole("combobox", { name: "Category", exact: true }).selectOption({ label: "Coffee & beverages" });
  await page.getByLabel("Shop / merchant").fill("ZUS Coffee");
  await page.getByLabel("Your share").fill("12.00");
  for (const [i, [n, a]] of [["Aina", "12.00"], ["Ben", "18.00"], ["Chong", "18.00"]].entries()) {
    if (i > 0) await page.getByRole("button", { name: "Add person" }).click();
    await page.getByPlaceholder("Name").nth(i).fill(n);
    await page.locator("input[inputmode=decimal]").nth(2 + i).fill(a);
  }
  await saveTx();
  await newTx("Someone paid me back");
  await page.getByLabel("Date").fill(d(9));
  await page.getByLabel("Amount").fill("18.00");
  await page.getByRole("combobox", { name: "Received in", exact: true }).selectOption({ label: "Maybank Savings · Bank" });
  await page.getByRole("combobox", { name: "Who paid you back?", exact: true }).selectOption({ label: "Ben — still owes RM18.00" });
  await saveTx();
  await page.goto("/reimbursements");
  await expect(page.getByText("Aina")).toBeVisible();
  await expect(page.locator("section", { hasText: "Still owed" }).first()).toContainText("RM30.00");
});

test("UAT-05 · card payment RM1,000 and AMEX statement: separate figures", async () => {
  await newTx("I paid my credit card");
  await page.getByLabel("Date").fill(d(26));
  await page.getByLabel("Amount").fill("1000.00");
  await page.getByRole("combobox", { name: "Paid from", exact: true }).selectOption({ label: "Maybank Savings · Bank" });
  await page.getByRole("combobox", { name: "Card", exact: true }).selectOption({ label: "Maybank AMEX · Credit card" });
  await saveTx();
  await page.goto("/cards");
  await page.getByRole("button", { name: "Add statement" }).click();
  await dialog().getByLabel("Statement date").fill(d(25));
  await dialog().getByLabel("Payment due date").fill(nextDue);
  await dialog().getByLabel("Statement balance").fill("1260.00");
  await dialog().getByLabel("Minimum payment").fill("63.00");
  await dialog().getByRole("button", { name: "Save statement" }).click();
  await expect(await tile("Owed now (Finsight)")).toHaveText("RM260.00");
  await expect(await tile("Last statement balance")).toHaveText("RM1,260.00");
  await expect(await tile("Minimum due")).toHaveText("RM63.00");
  await expect(await tile("Still to pay this statement")).toHaveText("RM260.00");
  await expect(await tile("Still to pay for minimum")).toHaveText("RM0.00");
});

test("UAT-06 · Father's RM3,000: unknown → RM2,500 held (RM2,000 paid to lawyer) → RM500 gift", async () => {
  await newTx("I received money");
  await page.getByLabel("Date").fill(d(12));
  await page.getByLabel("Amount").fill("3000.00");
  await page.getByRole("combobox", { name: "Received in", exact: true }).selectOption({ label: "Maybank Savings · Bank" });
  await page.getByLabel("From (optional)").fill("Father");
  await saveTx();
  await page.goto("/");
  await expect(page.getByText("PROVISIONAL", { exact: false }).first()).toBeVisible();
  await page.goto("/set-aside");
  await page.getByRole("button", { name: "What is this?" }).click();
  await dialog().getByText("I'm holding it for someone").click();
  await dialog().getByLabel("How much of it?").fill("2500.00");
  await dialog().getByLabel("From / for whom").fill("Father");
  await dialog().getByLabel("Purpose", { exact: true }).fill("Legal fees");
  await dialog().getByRole("button", { name: "Save" }).click();
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await expect(page.getByText("Holding for someone")).toBeVisible();
  await page.getByRole("button", { name: "Spend for them" }).click();
  await dialog().getByRole("combobox", { name: "Paid from", exact: true }).selectOption({ label: "Maybank Savings · Bank" });
  await dialog().getByLabel("Date").fill(d(15));
  await dialog().getByLabel("Amount").fill("2000.00");
  await dialog().getByLabel("What for").fill("Law firm");
  await dialog().getByRole("button", { name: "Save" }).click();
  await page.getByRole("button", { name: "What is this?" }).click();
  await dialog().getByText("A gift to me, free to use").click();
  await expect(dialog().getByLabel("How much of it?")).toHaveValue("500.00");
  await dialog().getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Not sure whose money this is")).toHaveCount(0);
});

test("UAT-07 · payslip breakdown added later never changes the bank deposit", async () => {
  const before = await page.request.get("/api/v1/reports/position").then((r) => r.json());
  await page.goto("/income");
  await page.getByRole("button", { name: "Add payslip breakdown" }).click();
  const f = async (l: string, v: string) => dialog().getByRole("textbox", { name: l, exact: true }).fill(v);
  await f("Basic salary", "4500.00");
  await f("Fixed allowance", "500.00");
  await f("EPF (you)", "550.00");
  await f("SOCSO", "24.75");
  await f("EIS", "9.90");
  await f("PCB / MTD (tax)", "120.00");
  await f("Net pay printed on payslip", "4295.35");
  await dialog().getByRole("button", { name: "Save breakdown" }).click();
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await expect(page.getByText("Breakdown", { exact: true })).toBeVisible();
  const after = await page.request.get("/api/v1/reports/position").then((r) => r.json());
  expect(after.cash_and_bank).toBe(before.cash_and_bank);
  expect(after.retirement_epf.amount).toBe("550.00");
});

test("UAT-08 · housing loan payment with unknown split stays provisional until breakdown", async () => {
  await page.goto("/accounts");
  await page.getByRole("button", { name: "Add account" }).first().click();
  await dialog().getByRole("combobox", { name: "Type", exact: true }).selectOption("loan");
  await dialog().getByLabel("Name", { exact: true }).fill("Housing loan");
  await dialog().getByRole("combobox", { name: "Kind of loan", exact: true }).selectOption("housing");
  await dialog().getByLabel("Amount owed today").fill("265000.00");
  await dialog().getByLabel("As of").fill(d(1));
  await dialog().getByRole("button", { name: "Add account" }).click();
  await newTx("I paid a loan");
  await page.getByLabel("Date").fill(d(27));
  await page.getByLabel("Amount").fill("1300.00");
  await page.getByRole("combobox", { name: "Paid from", exact: true }).selectOption({ label: "Maybank Savings · Bank" });
  await page.getByRole("combobox", { name: "Loan", exact: true }).selectOption({ label: "Housing loan · Loan" });
  await saveTx();
  await page.goto("/loans");
  await expect(page.getByText("RM1,300.00 payment waiting for split")).toBeVisible();
  await expect(page.getByText("RM265,000.00").first()).toBeVisible();
  await page.getByRole("button", { name: "Add breakdown" }).click();
  await dialog().getByLabel("Principal").fill("820.00");
  await dialog().getByLabel("Interest").fill("480.00");
  await dialog().getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("RM264,180.00").first()).toBeVisible();
  await expect(page.getByText("payment waiting for split")).toHaveCount(0);
});

test("UAT-09 · Netflix commitment on AMEX is a plan, not a transaction", async () => {
  const before = await page.request.get("/api/v1/transactions?limit=500").then((r) => r.json());
  await page.goto("/commitments");
  await page.getByRole("button", { name: "Add commitment" }).click();
  await dialog().getByLabel("Name", { exact: true }).fill("Netflix");
  await dialog().getByLabel("Provider").fill("Netflix");
  await dialog().getByRole("combobox", { name: "Paid with", exact: true }).selectOption({ label: "Maybank AMEX · Credit card" });
  await dialog().getByLabel("Day of month").fill("1");
  await dialog().getByLabel("Starts").fill(d(1));
  await dialog().locator("input[inputmode=decimal]").first().fill("55.00");
  await dialog().getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("on card — paid via card bill")).toBeVisible();
  const after = await page.request.get("/api/v1/transactions?limit=500").then((r) => r.json());
  expect(after.length).toBe(before.length);
});

test("UAT-10 · dashboard shows the expected figures", async () => {
  await page.goto("/");
  await expect(await stat("Cash & bank")).toHaveText("RM5,205.35");
  await expect(await stat("Spendable")).toHaveText("RM4,705.35");
  await expect(await stat("Credit cards")).toHaveText("RM260.00");
  await expect(await stat("Net worth")).toHaveText("−RM259,154.65");
  await expect(page.getByText("PROVISIONAL")).toHaveCount(0);
  const r = await page.request.get(`/api/v1/reports/period?period=calendar&anchor=${ym}`).then((x) => x.json());
  expect(r.personal_spending_total).toBe("20.00");
  expect(r.gross_merchant_spending.total).toBe("2068.00");
  expect(r.income.gross_known).toBe("5000.00");
});

test("UAT-11 · switching reporting period changes reports only", async () => {
  const before = await page.request.get("/api/v1/ledger/accounts").then((r) => r.json());
  await page.goto("/settings");
  await page.getByRole("combobox", { name: "Show months as", exact: true }).selectOption("salary_cycle");
  await expect(page.getByText("Saved.")).toBeVisible();
  const p = await page.request.get(`/api/v1/reports/period?anchor=${ym}`).then((r) => r.json());
  expect(p.kind).toBe("salary_cycle");
  expect(p.period.start).toBe(d(25));
  await page.getByRole("combobox", { name: "Show months as", exact: true }).selectOption("calendar");
  const after = await page.request.get("/api/v1/ledger/accounts").then((r) => r.json());
  expect(after).toEqual(before);
});

test("UAT-12 · reversing a mistaken entry keeps history and restores the balance", async () => {
  await newTx("I spent money");
  await page.getByLabel("Date").fill(d(28));
  await page.getByLabel("Amount").fill("50.00");
  await page.getByRole("combobox", { name: "Paid with", exact: true }).selectOption({ label: "Maybank Savings · Bank" });
  await page.getByRole("combobox", { name: "Category", exact: true }).selectOption({ label: "Miscellaneous" });
  await page.getByLabel("Note (optional)").fill("Typo entry");
  await saveTx();
  await page.getByText("Typo entry").first().click();
  await dialog().getByPlaceholder("Why? e.g. entered twice").fill("entered by mistake");
  await dialog().getByRole("button", { name: "Reverse" }).click();
  await expect(dialog().getByText("Reversed.")).toBeVisible();
  await page.goto("/");
  await expect(await stat("Spendable")).toHaveText("RM4,705.35");
});

test("UAT-13 · logout ends the session", async () => {
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL(/\/login/);
  expect((await page.request.get("/api/v1/reports/position")).status()).toBe(401);
});

test("UAT-14 · repeated wrong passwords lock the login", async () => {
  await page.goto("/login");
  for (let i = 0; i < 5; i++) {
    await page.getByLabel("Password").fill(`wrong-${i}-password`);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByText(/isn't right|Too many attempts/)).toBeVisible();
  }
  await page.getByLabel("Password").fill(PW);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/Too many attempts/)).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
});
