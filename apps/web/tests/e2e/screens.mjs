// Visual smoke check: logs in, visits every screen (desktop + phone), records console errors, saves screenshots.
import { chromium } from "@playwright/test";

const BASE = process.env.BASE || "http://localhost:3000";
const PW = process.env.FINSIGHT_SMOKE_PASSWORD;
const OUT = process.env.OUT || "./tests/e2e/shots";
const routes = ["/", "/transactions", "/transactions/new", "/accounts", "/income", "/cards", "/loans", "/set-aside", "/reimbursements", "/commitments", "/settings", "/setup"];

const browser = await chromium.launch();
const errors = [];
for (const [name, viewport, scheme] of [["desktop", { width: 1360, height: 900 }, "light"], ["phone", { width: 390, height: 844 }, "dark"]]) {
  const ctx = await browser.newContext({ viewport, colorScheme: scheme });
  const page = await ctx.newPage();
  page.on("console", (m) => m.type() === "error" && errors.push(`${name} ${page.url()}: ${m.text()}`));
  page.on("pageerror", (e) => errors.push(`${name} ${page.url()}: ${e.message}`));
  await page.goto(`${BASE}/login`);
  await page.screenshot({ path: `${OUT}/${name}-login.png`, fullPage: true });
  await page.fill("input[type=password]", PW);
  await page.click("button[type=submit]");
  await page.waitForURL(`${BASE}/`);
  for (const r of routes) {
    await page.goto(`${BASE}${r}`);
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(400);
    const file = `${OUT}/${name}-${r === "/" ? "dashboard" : r.slice(1).replaceAll("/", "-")}.png`;
    await page.screenshot({ path: file, fullPage: true });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    if (overflow) errors.push(`${name} ${r}: horizontal overflow`);
  }
  await ctx.close();
}
await browser.close();
console.log(errors.length ? errors.join("\n") : "NO CONSOLE ERRORS, NO OVERFLOW");
