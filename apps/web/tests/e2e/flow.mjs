// Interactive flow through the real UI (CR-001/002 manual paths).
import { chromium } from "@playwright/test";
const BASE = process.env.BASE || "http://localhost:3000";
const b = await chromium.launch();
const page = await (await b.newContext({ viewport: { width: 1360, height: 900 } })).newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
await page.goto(`${BASE}/login`);
await page.fill("input[type=password]", process.env.FINSIGHT_SMOKE_PASSWORD);
await page.click("button[type=submit]");
await page.waitForURL(`${BASE}/`);

// classify RM2,500 of the unknown money as held for Father
await page.goto(`${BASE}/set-aside`);
await page.getByRole("button", { name: "What is this?" }).click();
await page.getByText("I'm holding it for someone").click();
const dlg = page.locator("dialog[open]");
await dlg.locator("input[inputmode=decimal]").first().fill("2500.00");
await dlg.getByPlaceholder("e.g. Father").fill("Father");
await dlg.getByPlaceholder("e.g. Legal fees for the house").fill("Legal fees");
await dlg.getByRole("button", { name: "Save" }).click();
await page.waitForTimeout(800);
await page.screenshot({ path: "tests/e2e/shots/flow-set-aside.png", fullPage: true });

// add an AMEX statement
await page.goto(`${BASE}/cards`);
await page.getByRole("button", { name: "Add statement" }).click();
const c = page.locator("dialog[open]");
await c.locator("input[type=date]").nth(0).fill("2026-10-25");
await c.locator("input[type=date]").nth(1).fill("2026-11-14");
await c.locator("input[inputmode=decimal]").nth(0).fill("1260.00");
await c.locator("input[inputmode=decimal]").nth(1).fill("63.00");
await c.getByRole("button", { name: "Save statement" }).click();
await page.waitForTimeout(800);
await page.screenshot({ path: "tests/e2e/shots/flow-cards.png", fullPage: true });

const pos = await page.evaluate(() => fetch("/api/v1/reports/position").then((r) => r.json()));
console.log(JSON.stringify({ cash: pos.cash_and_bank, spendable: pos.spendable_cash, holding: pos.holding_for_others, nw: pos.net_worth }));
console.log(errors.length ? "PAGE ERRORS: " + errors.join(" | ") : "no page errors");
await b.close();
