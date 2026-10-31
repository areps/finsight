# Phase 1 — UI Screen Structure

> **Revision 1.1 (G1 review):** CR-001/002 approved (Cards and Money set aside in Ph 1); Loans screen with payments awaiting split; Someone still owes me; gross vs personal spending; Commitments & Subscriptions (Ph 1 manual, Ph 3 discovery); separate monthly totals; plain-language glossary.

- Next.js App Router, shadcn/ui, Tailwind, Lucide, Recharts.
- Brand tokens come from the logo (FR-BRAND-04): ink `#1A2024`, green `#168663 → #0E7053`. Light and dark themes. Mobile-first: bottom nav on phones, sidebar on desktop.
- Language is plain, with no accounting jargon in the default UI (FR-UI-03). A "Show ledger lines" toggle reveals postings for anyone who wants them.

## 1. Navigation (Phase 1)

```
Dashboard · Transactions · Accounts · Income · Cards · Loans · Money set aside · Someone owes me · Commitments · Settings
```
CR-001 and CR-002 are approved, so Cards, Money set aside and Someone owes me are full Phase 1 screens. Commitments is manual in Phase 1; the "Possible new …" review appears in Phase 3.
Later-phase items (Imports, Loans & Financing, BNPL, Forecast, Insights, AI Analyst…) aren't shown until built (FR-ONB-02).

## 2. Screens

| Route | Screen | Contents | SRS |
|---|---|---|---|
| `/login` | **Login** | Finsight lockup, password field, error/lockout message with retry time. No "forgot password" link; the hint reads "Reset on the server with `finsight set-password`". | FR-AUTH-01/06, FR-BRAND-03 |
| `/setup` | **Guided setup** (first run, resumable, every step skippable) | Steps: ① Bank & eWallet accounts (opening balances) · ② Credit cards (limit, statement day, due day, current outstanding) · ③ Salary (source, employer, deposit account, optional payday, worker status local/foreign) · ④ First manual salary record (net, optional breakdown) · ⑤ Done → dashboard. Progress bar; "Skip for now". | FR-ONB-01..04, FR-INC-01/20 |
| `/` | **Dashboard — My Money** | See §3 | FR-UI-01/03, FR-ONB-05/06 |
| `/transactions` | **Transactions** | Filterable list (date, account, type, category, search). Row: date, plain description, account, amount, type chip (Spend / Transfer / Reload / Card payment / Shared / Reimbursement / Unknown money / Salary). Row → detail drawer: what happened, effect summary ("Your spending: RM0 · TNG +RM200 · AMEX owed +RM200"), ledger lines toggle, **Reverse** (with reason), **Change category**. | FR-TXN-01/02/04/05, FR-UI-08 |
| `/transactions/new` | **Add transaction** | Step 1 "What happened?" big choices: *I spent money* · *I moved money between my accounts* · *I topped up an eWallet* · *I paid my credit card* · *I paid for others (split)* · *Someone paid me back* · *I received money (not sure what it's for)* · *I received other income* · *I paid a loan*. Step 2 is a short form per kind. Step 3 is a confirmation card showing the **effect before saving**. | FR-TXN-02, FR-CC-01/02, FR-SHARE-01, AQ-06 |
| `/accounts` | **Accounts** | Grouped: Bank · eWallet · Cash · Credit cards · Loans · Other. Each card shows balance and spendable (if any money is set aside). Add account. | FR-ACC-01/05 |
| `/accounts/[id]` | **Account detail** | Balance, "of which set aside" breakdown by fund, running-balance list, opening balance, archive. | FR-LED-06 |
| `/income` | **Income** | Sources list (payday shown, or "Payday not set — set it to use salary-cycle view"). Records per period: net, gross (if known), deductions summary, status chip (*Net only* / *Breakdown*). Add record (409 duplicate period → friendly message). "Add breakdown" on a net-only record shows "Your bank deposit won't change". | FR-INC-01/02/20, FR-PER-02, AQ-02 |
| `/cards` | **Credit cards** | Per card, every figure in its **own labelled tile**: *Owed now (Finsight)* · *Bank says (date)* if entered · *Last statement balance* · *Minimum due* · *Still to pay this statement* · *Still to pay for minimum* · *Planned payments* + shortfall vs minimum · *Due in N days* · utilisation bar. Estimated figures carry an **Estimate** badge (none in Ph 1). | FR-CC-03/13 (design), CR-001 |
| `/set-aside` | **Money set aside** | Three sections, never merged: **Ownership unresolved** (e.g. "RM3,000 from Father — what is this?" → Classify dialog with **amount** (classify part now, rest later), and, if some was already spent, "was this payment for them or for you?": *Holding for someone* / *Gift for a purpose* / *Gift, free to use* / *My income* / *A loan* / *Repayment of money owed*) · **Holding for others** (balance, Spend for them, Return) · **My money set aside** (Release, Spend for purpose) + "Set aside money". | FR-PASS-07/08, AQ-06, BR-EAR-01..04 |
| `/loans` | **Loans** | Per loan: *Remaining loan balance* (principal) · *Interest/profit due* · **"RM1,300 payment waiting for split"** with *Add breakdown* (from the lender statement) · *Bank says (date)* · *Settlement quote (date)* · instalment history. Badge **Provisional** while a split is pending. Islamic loans use "profit" wording. | CR-003, FR-LOAN-06/13 |
| `/reimbursements` | **Someone still owes me** | Per person: total owed, each purchase (merchant, date, total paid, their share, already paid back, still owed). *Record payback* (partial allowed; pick which purchases it covers or let Finsight apply it oldest first). | FR-SHARE-03/05, CR-006 |
| `/commitments` | **Commitments & Subscriptions** | **Ph 1 (manual):** *Total monthly commitments*, split into Subscriptions · Bills · Loan & instalment payments. Active list (provider, amount or range, how it's paid: "on AMEX" / "from Maybank" / "from salary"), *Upcoming payments* (30 days), *Ending soon*, Add commitment, link a past payment. **Ph 3 adds:** *Possible new subscription/bill/instalment* review cards (evidence list, frequency, typical amount, next expected, what's missing) with Confirm · Edit · Merge with existing · One-time · It's a habit · Dismiss · Ignore this merchant · Review later; *Amounts that went up*; *Needs checking* (missed charge vs missing statement). A separate **Spending habits** tab (e.g. "ZUS Coffee ~weekly, RM12") is never counted as commitments. | FR-COM, CR-005 |
| `/settings` | **Settings** | Reporting period (Calendar month default / Salary cycle — disabled until payday set), paydays per source, worker status & Lindung 24 Jam participation per source, card "remaining due counts refunds" option, AI (shown **Off**, "available from Phase 2"), password (info only: changed on the server), theme, data completeness. | FR-PER-01/02/04, FR-INC-20 |

## 3. Dashboard (Phase 1)

```
┌───────────────────────────────────────────────────────────────┐
│  My Money                              Period: Oct 2026 ▾      │
├───────────────┬───────────────┬───────────────┬───────────────┤
│ Spendable     │ Cash & bank   │ Credit cards  │ Net worth     │
│ RM 2,140.20   │ RM 5,140.20   │ RM 1,240.00   │ RM 18,300 ⓘ   │
│ free to use   │ all accounts  │ owed now      │ PROVISIONAL   │
├───────────────┴───────────────┴───────────────┴───────────────┤
│ Set aside: RM 3,000 ownership unresolved → Classify            │
├───────────────────────────────────────────────────────────────┤
│ This month: Take-home RM4,295.35 · Your actual spending RM20   │
│ (total paid at shops RM68 incl. RM48 for others)               │
│ Monthly totals: Spending · Debt payments · Money out of bank   │
│ Top categories (bar list)                                      │
├───────────────────────────────────────────────────────────────┤
│ Setup checklist (until dismissed) · Data completeness           │
└───────────────────────────────────────────────────────────────┘
```
- **Provisional** badge (ⓘ): "RM3,000 of your balance has unresolved ownership. Net worth is between RM15,300 and RM18,300 until you classify it." (AQ-06)
- Each tile opens its explanation: formula + contributing accounts/postings (FR-UI-08).
- Spending excludes reloads, transfers, card payments, reimbursements and loan principal by construction. A small "What counts as spending?" link explains this.
- Retirement (EPF, unverified) appears on a secondary line under net worth, never in Cash or Spendable.
- **Three monthly totals, never mixed** (commitments.md §6 R8): *Your spending* (what you consumed) · *Debt payments* (cards, loans, BNPL) · *Money out of your bank* (actual cash leaving). Each has a "Why is this different?" explainer. For example, Netflix on AMEX counts in spending when charged, but leaves your bank only when you pay the AMEX bill.
- **Net worth provisional** also covers loan payments waiting for a split: "between RM X and RM Y until you add the breakdown".

## 3a. Plain-language glossary (UI copy → ledger concept, never shown as jargon)

| UI says | Means |
|---|---|
| Money set aside | fund-tagged cash (earmark / held / unresolved) |
| Not sure whose money this is | unresolved ownership (9100) |
| Holding for someone | held for others (2400) |
| Someone still owes me | reimbursement receivable (1310) |
| Your actual spending | personal expense postings |
| Total paid at shops | gross merchant spending (events) |
| Remaining loan balance | principal outstanding |
| Payment waiting for split | 9200 awaiting allocation |
| Upcoming payment | commitment occurrence |
| Possible new subscription | commitment candidate (Ph 3) |
| Review this transaction | any item needing a decision |

## 4. States & feedback
- **Empty states** name the next action ("Add your first bank account").
- **Errors** say what went wrong and how to fix it. Example: "This salary period is already recorded for Acme — open it to add the breakdown."
- **Effect preview** before every save, plus a toast after it ("Saved · Spending unchanged · TNG +RM200").
- Destructive-sounding actions (Reverse) require a reason and show that the original stays in history.

## 5. Accessibility & responsiveness (NFR-UX)
Keyboard-operable forms, visible focus, labelled inputs, contrast checked in both themes (axe in CI), `tabular-nums` for amounts, and layouts down to 360 px width.
