# Finsight — Accounting Model

| | |
|---|---|
| Version | 1.1-draft (G1 review revision — CR-003..CR-008) |
| Baseline | SRS v0.5 (G0), domain reference v0.3, AQ-01..06 accepted |
| Owner module | `apps/api/src/finsight/ledger` (+ templates in `transactions/rules.py`) |

All amounts below are **illustrative**, not statutory figures. Every example is executed by `docs/design/phase-1/verification/worked_examples.py` (scenarios S1–S6). Its recorded output is in `worked_examples.out.txt`.

---

## 1. Conventions

- **Double entry.** A *journal* has ≥ 2 *postings*. Each posting has a signed `amount` (**debit = +, credit = −**), and Σ amounts of a journal = 0 (INV-01).
- **Normal balances:**

  | Class | Normal balance | Displayed sign |
  |---|---|---|
  | Asset | debit | balance as-is |
  | Liability | credit | negated (shown positive = owed) |
  | Equity | credit | negated |
  | Income | credit | negated |
  | Expense | debit | as-is |
  | Suspense | either (normally credit) | own line, never merged |

- **Immutable.** Posted journals and postings are never updated or deleted (INV-08). Corrections are **reversal** (full mirror, `reverses_journal_id`) or **reclassification** (a new journal moving amounts between non-cash accounts or fund tags, `corrects_journal_id`).
- **Cash evidence.** Every cash posting carries an evidence status, recorded in the append-only `posting_evidence` table: `unverified_manual` → `user_confirmed` → `statement_reconciled` (Phase 2). Correction rules depend on what is being corrected (INV-09a/b/c in §7):
  - **Classification-only corrections** (classify, reclassify, recategorise, loan allocation, salary breakdown, EPF reconciliation, fund movements) contain **no** `cash_movement` lines, so bank and eWallet balances can't change.
  - **Statement-reconciled cash** can't be reversed. Only its counter-side can be reclassified.
  - **Genuinely wrong manual entries** (`unverified_manual` or `user_confirmed`) can be reversed. A full mirror journal is posted with a mandatory reason; the balance changes, and the audit trail shows both journals. `user_confirmed` entries need an extra confirmation step.
- **Currency.** MYR only in Phase 1 (`CHECK currency = 'MYR'`). FX fields arrive in Phase 2 (FR-FX); the ledger always records settled MYR.
- **Dates.** `effective_date` (business date, MYT) drives reports; `posted_at` (UTC) is the audit timestamp.

## 2. Chart of accounts (Phase 1 seed)

Accounts are hierarchical. **Leaf** accounts receive postings; parents are roll-ups. Each `financial_account` (a real bank, card, eWallet or loan) is backed by exactly one leaf ledger account created automatically under its parent. Codes are stable; names are user-facing and plain-language.

### 1000 Assets
| Code | Account | Notes |
|---|---|---|
| 1100 | Bank accounts | one leaf per bank account (e.g. `1100-01 Maybank Savings`); **liquid**, fund-tagged |
| 1150 | Cash on hand | liquid, fund-tagged |
| 1200 | eWallets | one leaf per eWallet (`1200-01 Touch 'n Go`); liquid, fund-tagged |
| 1300 | Money owed to me | |
| 1310 | ↳ Reimbursements due | one leaf; **per person via `counterparty_id` on postings** (FR-SHARE) |
| 1320 | ↳ Salary due | payslip posted before the deposit arrives (AQ-01) |
| 1330 | ↳ Tax refund due | only when assessed/filed (BR-TAX-01a) |
| 1340 | ↳ Loans I gave | one leaf; per person via `counterparty_id` |
| 1400 | Retirement | non-liquid |
| 1410 | ↳ EPF | employee EPF always posts here (BR-EPF-03); label "unverified" while tracking is off |
| 1500 | Investments | non-liquid (ASB etc., Phase 4) |
| 1600 | Property | non-liquid (Phase 4) |
| 1900 | Other assets | |

### 2000 Liabilities
| Code | Account | Notes |
|---|---|---|
| 2100 | Credit cards | one leaf per card (`2100-01 Maybank AMEX`) |
| 2200 | Buy now pay later | per provider (Phase 4) |
| 2300 | Loans & financing | per contract, **two leaves**: principal (`2310-01` housing principal) and accrued interest/profit due (`2311-01`). Families: 2310/2311 Housing, 2320/2321 ASBF, 2330/2331 Personal, 2340/2341 Hire purchase, 2350/2351 PTPTN, 2360/2361 Non-bank (e.g. SLoan), 2370 Employer advance, 2380 Family/personal loan |
| 2400 | Money I'm holding for others | one leaf; **per holding via `fund_id`** (+ counterparty) (BR-EAR-01) |
| 2500 | Income tax payable | only when assessed |
| 2900 | Other payables | |

### 3000 Equity
| Code | Account | Notes |
|---|---|---|
| 3100 | Opening balances | offsets for balances entered at onboarding |
| 3200 | Reconciliation adjustments | AQ-04: explicit, labelled, user-posted only |
| 3900 | Accumulated surplus | **computed** in reports (no closing entries) |

### 4000 Income
| Code | Account | Notes |
|---|---|---|
| 4100 | Salary | 4110 Basic · 4120 Fixed allowances · 4130 Variable allowances · 4140 Overtime · 4150 Bonus · 4160 Commission · 4170 Arrears · 4190 Other earnings |
| 4199 | Salary — net, unverified | AQ-02 provisional salary (no payslip yet) |
| 4200 | Other income | 4210 Freelance/side · 4220 Rental · 4290 Other |
| 4300 | Investment income | 4310 Interest/hibah/profit · 4320 Dividends/distributions · 4330 EPF dividends (non-cash, credited to 1410) |
| 4400 | Gifts received | owned gifts, incl. owned-earmarked (BR-EAR-02) |
| 4700 | Employer retirement contribution | **non-cash**; only if EPF tracking on; excluded from every cash/affordability figure (BR-EPF-06) |

### 5000 Expenses
| Code | Account | Notes |
|---|---|---|
| 5100–5590 | Spending categories | one leaf per FR-SPEND-01 category: 5110 Food & dining, 5120 Coffee & beverages, 5130 Groceries, 5140 Food delivery, 5210 Shopping, 5220 Clothing, 5230 Electronics, 5310 Transport, 5320 Petrol, 5330 Toll, 5340 Parking, 5350 Public transport, 5410 Entertainment, 5420 Gaming, 5430 Travel, 5440 Personal care, 5450 Healthcare, 5460 Education, 5470 Insurance, 5480 Housing & utilities, 5490 Subscriptions, 5510 Gifts given, 5520 Family support, 5590 Miscellaneous |
| 5599 | Uncategorised spending | real spending awaiting a category (still an expense) |
| 5800 | Statutory & tax | 5810 SOCSO (invalidity) · 5820 Lindung 24 Jam (SKBBK) · 5830 EIS · 5850 Income tax withheld (PCB) · 5860 Income tax adjustments (assessed) · 5870 Zakat |
| 5900 | Financing & bank costs | 5910 Card finance charges · 5920 Card fees · 5930 Late charges · 5940 Loan interest/profit · 5950 BNPL fees · 5960 FX fees · 5990 Bank charges |

Subcategories (e.g. "Food delivery → GrabFood") are **tags** on postings, not accounts. That keeps the chart stable.

### 9000 Suspense
| Code | Account | Notes |
|---|---|---|
| 9100 | Unresolved ownership | one leaf; **per item via `fund_id`**. **Not income, not a liability** (AQ-06). Normally a credit balance. |
| 9200 | Financing payments awaiting allocation | one leaf; **per loan via `counterparty_id`/financing account**. Real cash already paid to a lender, principal/interest split not yet known (CR-003). Normally a debit balance. Never reduces principal. |

## 3. Fund tags — earmarks, money held for others, unresolved ownership (ADR-0003)

Problem: the father's RM3,000 sits physically in the Maybank account. The Maybank ledger balance must keep matching the Maybank statement (INV-09), yet the app must know that part of that cash isn't freely spendable, and why.

Solution: a **fund** dimension on postings to liquid accounts (`posting.fund_id`; `NULL` = free money).

| Fund kind | Meaning | Offsetting account | In net worth? | In spendable cash? |
|---|---|---|---|---|
| *(none)* | Free money | — | yes | **yes** |
| `owned_earmark` | My money set aside for a purpose (e.g. gift for legal fees) | none (stays my asset; income already recognised in 4400) | yes | no |
| `held_for_others` | Someone else's money I'm holding/passing through | 2400 Money I'm holding for others | no (liability offsets it) | no |
| `unresolved` | Ownership not yet known | 9100 Unresolved ownership | **provisional** (counted, flagged) | no |
| `reserved` *(Phase 4)* | My free money I chose to reserve (e.g. card repayment) | none | yes | no |

**Fund rules (enforced by `ledger.service`, property-tested):**
- **F1.** A posting may carry a fund tag only if its account is a liquid asset (1100, 1150, 1200 leaves) **or** that fund's own offset account (2400 for `held_for_others`, 9100 for `unresolved`). Nowhere else.
- **F2.** For every fund, the tagged cash balance across all accounts must stay ≥ 0. You can't spend more earmarked money than exists.
- **F3.** For `unresolved` and `held_for_others` funds, at every point in time: Σ tagged liquid-account postings = −Σ offset-account postings carrying the same fund. In words: the cash set aside equals what's owed or unresolved. Spending held money on its purpose reduces both sides in one journal (T10).
- **F4.** A **fund movement** (retag) is a journal with two postings on the **same account**, differing only in fund (`Dr Maybank[new fund] / Cr Maybank[old fund]`, `line_role = fund_movement`). The account's net balance is unchanged, so the statement match is unchanged.
- **F5.** A transfer between own accounts keeps the fund (`Dr TNG[f] / Cr Maybank[f]`). Earmarked money doesn't lose its tag by moving.
- **F6.** Statement matching (Phase 2) considers only `cash_movement` postings. Fund movements never match statement lines.

### 3.1 Reporting treatment of suspense (9100, 9200) — formal

- **Balance sheet.** Assets and liabilities are reported in full: real cash is never omitted. Suspense is shown in its **own section** between liabilities and equity ("Awaiting your confirmation"), never netted into either.
- **Base net worth** `NW = Σ assets − Σ liabilities`. Suspense is excluded from both sides.
  - Unresolved receipts (9100, credit `Y`): the cash is in assets, but ownership is unknown. True NW ∈ **[NW − Y, NW]** (lower bound: none of it is mine).
  - Payments awaiting allocation (9200, debit `Z`): cash has left, but the principal reduction is unknown. True NW ∈ **[NW, NW + Z]** (upper bound: all of it was principal).
  - Combined display: **"Net worth RM NW (provisional) — between RM NW−Y and RM NW+Z"**, plus one line per open item. `provisional = (Y ≠ 0 or Z ≠ 0)`.
- **Spendable cash** excludes `unresolved` and `held_for_others` cash (and owned earmarks). 9200 doesn't affect spendable (the cash is already gone).
- **Income/spending.** Suspense is never income or spending. Classification moves amounts into income/expense/liability on the classification date, and the original receipt or payment date is kept on the event for period reporting.
- **INV-06 with suspense:** Δ NW = income − expense − Δ(9100 + 9200). Verified in S1–S4.

### 3.2 Partial classification (verified S2)
RM3,000 received with unknown ownership; later, RM2,500 is confirmed as held for Father and RM500 stays unresolved.

| Step | Journal | Maybank (U1 / H1 / free) | 9100 | 2400 | NW (range) |
|---|---|---|---|---|---|
| start | opening 1,000 | 0 / 0 / 1,000 | 0 | 0 | 1,000 |
| receive | `Dr 1100-01[U1] 3000 · Cr 9100[U1] 3000` | 3,000 / 0 / 1,000 | −3,000 | 0 | 4,000 provisional (1,000–4,000) |
| classify 2,500 held | `Dr 9100[U1] 2500 · Cr 2400[H1] 2500 · Dr 1100-01[H1] 2500 · Cr 1100-01[U1] 2500` | 500 / 2,500 / 1,000 | −500 | −2,500 | 1,500 provisional (1,000–1,500) |
| classify 500 free gift | `Dr 9100[U1] 500 · Cr 4400 500 · Dr 1100-01[free] 500 · Cr 1100-01[U1] 500` | 0 / 2,500 / 1,500 | 0 | −2,500 | 1,500 (final) |

The Maybank total stays 4,000 throughout. F3 holds at every step (U1 cash = −9100[U1]; H1 cash = −2400[H1]).

### 3.3 Spending money while ownership is still unresolved (verified S2X)
You may pay the law firm before deciding what Father's money is. That outflow attaches to the unresolved item:
`Dr 9100[U1] +2800 / Cr 1100-01[U1] −2800` (T08b).
Classification then reclassifies the **whole item history**:
- **Held for Father:** `Dr 9100[U1] 3000 · Cr 2400[H1] 3000 · Dr 2400[H1] 2800 · Cr 9100[U1] 2800` + retag the remaining 200 → spending 0, 2400 = 200.
- **Gift, earmarked:** `Dr 9100[U1] 3000 · Cr 4400 3000 · Dr 5480 2800 · Cr 9100[U1] 2800` + retag the remaining 200 → spending 2,800 (my expense, funded by the gift), 200 earmarked.

### 3.4 Formal verification of the nine suspense properties (review B2)

| # | Property | Mechanism | Proof |
|---|---|---|---|
| 1 | Every journal balances | DB deferred trigger + service check | INV-01; script asserts on every post |
| 2 | Real bank balances unchanged by classification | classification journals have no `cash_movement` lines; fund movements net 0 per account | INV-09a; S1 J9, S2 C1/C2, S2X |
| 3 | Unresolved ≠ income | credit side is 9100 (suspense), not 4xxx | S2a income = 0 |
| 4 | Third-party funds not personal | cash stays in assets (real), offset by 2400 liability. Net worth and "my money" exclude them. Spendable excludes them. | S2b NW 1,500 not 4,000 |
| 5 | Owned earmarks ≠ liabilities | owned earmark has no offset account; income in 4400; counted in NW; excluded only from spendable | S2X gift variant |
| 6 | Balance sheet never omits real cash | assets always = all liquid balances, all funds | S2 cash 4,000 at every step |
| 7 | NW provisional while unresolved | §3.1 range | S2a/S2b |
| 8 | Resolving creates no duplicate cash | as #2 | Maybank total constant |
| 9 | Fund tags reconcile with offsets | F3 checked after every journal | script F3 assertion |


## 4. Journal templates (Phase 1 manual event kinds)

Templates are pure functions in `transactions/rules.py`: `build_journal(event) → JournalDraft`. Each line below is `account [fund] amount`.

### T01 Spend (bank / eWallet / card) — FR-TXN-02
```
Dr 5110 Food & dining            +12.00
Cr 2100-01 Maybank AMEX          −12.00      (or Cr 1100-xx / 1200-xx [free])
```

### T02 Refund of a purchase
```
Dr 2100-01 Maybank AMEX          +12.00
Cr 5110 Food & dining            −12.00      (reduces spending; never income)
```

### T03 Transfer between own accounts — FR-CF-03
```
Dr 1100-02 CIMB Savings [f]     +500.00
Cr 1100-01 Maybank Savings [f]  −500.00      one journal, two cash lines, no income/expense
```

### T04 eWallet reload from credit card — FR-CC-01, AT-01
```
Dr 1200-01 Touch 'n Go          +200.00
Cr 2100-01 Maybank AMEX         −200.00      expense = 0
(+ Dr 5920 Card fees / Cr 2100-01 if a reload fee is charged)
```
Then the RM8 parking spend from TNG: `Dr 5340 Parking +8.00 / Cr 1200-01 −8.00`. Total expense: **RM8**.

### T05 Card repayment — FR-CC-02, AT-02
```
Dr 2100-01 Maybank AMEX         +200.00
Cr 1100-01 Maybank Savings      −200.00      liability down, cash down, no expense
```

### T06 Shared purchase, I paid — FR-SHARE-01/02, AT-05 (manual split in Phase 1)
```
Dr 5120 Coffee & beverages       +12.00      my share
Dr 1310 Reimbursements due:Aina  +12.00
Dr 1310 Reimbursements due:Ben   +18.00
Dr 1310 Reimbursements due:Chong +18.00
Cr 2100-01 Maybank AMEX          −60.00      card liability is the full RM60
```
**Event model (CR-006, gross vs personal):** the `transaction_event` keeps the **gross merchant amount (RM60)**, merchant, original payment instrument (AMEX) and **portions** (`event_portion`: personal 12; reimbursable Aina 12 / Ben 18 / Chong 18). The ledger records only the economics. Gross-merchant reports read events; personal-spending reports read expense postings. INV-11: for every purchase event, gross = Σ portions = |card/cash credit line|.

### T07 Reimbursement received (full or partial)
```
Dr 1100-01 Maybank Savings       +18.00
Cr 1310 Reimbursements due [Ben] −18.00      never income (FR-SHARE-04)
```
Each receipt creates a `reimbursement_settlement(portion_id, posting_id, amount)` row, so partial and multi-payment settlements are tracked per person. One receipt can settle several portions (one row per portion). Outstanding per portion = portion amount − Σ settlements (verified S1: reimbursable 48, reimbursed 18, still owed 30).

### T08 Money received, ownership unknown — AQ-06, AT-130
```
Dr 1100-01 Maybank Savings [unresolved:U1]  +3000.00     real cash, reconciles to statement
Cr 9100 Unresolved ownership [U1]           −3000.00     not income, not a liability
```
Effect: bank +3,000 · spendable +0 · net worth +3,000 **provisional** (RM3,000 unresolved).

### T08b Spend while ownership unresolved (verified S2X)
```
Dr 9100 Unresolved ownership [U1]   +2800.00
Cr 1100-01 Maybank [U1]             −2800.00   (cash_movement)
```

### T09 Classify unresolved funds — full or **partial** (reclassification; no cash movement)
Each option is one journal: it clears suspense **and** retags the cash on the same account (F4). The bank's net balance is unchanged. Any amount ≤ the unresolved balance may be classified; the rest stays unresolved (§3.2). If the item already has outflows (T08b), the classification reclassifies them too (§3.3).

| Classified as | Postings |
|---|---|
| **Third-party money I'm holding** | `Dr 9100 [U1] +3000` · `Cr 2400 [held:H1] −3000` · `Dr 1100-01 [held:H1] +3000` · `Cr 1100-01 [unresolved:U1] −3000` |
| **Gift to me, earmarked** | `Dr 9100 [U1] +3000` · `Cr 4400 Gifts received −3000` · `Dr 1100-01 [owned_earmark:E1] +3000` · `Cr 1100-01 [unresolved:U1] −3000` |
| **My income** | `Dr 9100 +3000` · `Cr 4xxx −3000` · retag `[unresolved]` → free |
| **Loan to me** | `Dr 9100 +3000` · `Cr 2380 Family loan −3000` · retag → free |
| **Reimbursement** | `Dr 9100 +3000` · `Cr 1310 −3000` · retag → free |

### T10 Pay out of earmarked or held money — FR-PASS-05
- **Held for others** (agency): `Dr 2400 [held:H1] +2800 / Cr 1100-01 [held:H1] −2800`. Not my expense. RM200 stays `[held]` and owed back or awaiting purpose (FR-PASS-07).
- **Owned earmark** (gift): `Dr 5480 Housing & utilities (tag: legal fees) +2800 / Cr 1100-01 [owned_earmark:E1] −2800`. My expense, funded by the gift; gross and funding source both visible (FR-PASS-06). RM200 stays earmarked.
- **Resolve remainder:**
  - return → `Dr 2400 / Cr Bank[held]` (cash out)
  - release earmark → fund movement `[owned_earmark]` → free
  - reclassify → T09-style journal

### T11 Salary — manual, net only — FR-INC-02, AQ-02
```
Dr 1100-01 Maybank Savings           +4295.35   (cash_movement)
Cr 4199 Salary — net, unverified     −4295.35
```

### T12 Salary — manual or payslip with breakdown, deposit already recorded — AQ-01 + AQ-02, AT-129
Illustrative payslip: basic 4,500 + allowance 500 = gross 5,000. EPF 550 · SOCSO 24.75 · EIS 9.90 · PCB 120 → net 4,295.35.

**Non-cash reclassification journal** (`corrects_journal_id` = T11 journal; **zero cash lines**):
```
Dr 4199 Salary — net, unverified     +4295.35   (clears provisional net)
Dr 1410 EPF                           +550.00
Dr 5810 SOCSO (invalidity)             +24.75
Dr 5830 EIS                             +9.90
Dr 5850 Income tax withheld (PCB)     +120.00
Cr 4110 Basic                        −4500.00
Cr 4120 Fixed allowances              −500.00
                                      Σ = 0
```
- The bank line from T11 is untouched. Salary income now = 5,000 gross, recognised once (INV-07).
- **Deposit ≠ net** (e.g. deposit 4,300.00): the reclassification still clears only 4,295.35, so RM4.65 stays on 4199 and is flagged "unexplained salary difference" for the user to classify (AT-88). Nothing is plugged.

### T13 Salary — payslip first, deposit later
```
Payslip journal:  Dr 1320 Salary due +4295.35, Dr 1410 +550, Dr 5810 +24.75, Dr 5830 +9.90, Dr 5850 +120 / Cr 4110 −4500, Cr 4120 −500
Deposit journal:  Dr 1100-01 +4295.35 / Cr 1320 Salary due −4295.35
```

### T14 Loan / financing payment — split **known** at entry (e.g. lender breakdown available) — FR-LOAN-06
```
Dr 2310-01 Housing principal          +820.00
Dr 5940 Loan interest/profit          +480.00
Cr 1100-01 Maybank Savings           −1300.00
```

### T14a Loan / financing payment — split **unknown** (default when no breakdown is available) — CR-003, verified S3
```
Dr 9200 Awaiting allocation [Housing loan]   +1300.00
Cr 1100-01 Maybank Savings                   −1300.00   (cash_movement, real and confirmed)
```
- Principal stays at its last known figure (265,000). **No principal reduction and no financing cost is invented.**
- The loan shows "RM1,300 payment awaiting split". Net worth is provisional with range [NW, NW + 1,300].
- Debt service and cash outflow count the 1,300 once.

### T14b Allocation once authoritative data arrives (lender statement, schedule, Phase 4 contract) — no cash lines
```
Dr 2310-01 Housing principal                 +820.00
Dr 5940 Loan interest/profit                 +480.00
Cr 9200 Awaiting allocation [Housing loan]  −1300.00
```
**Presentation while a split is pending** (verified S3a):

| Shown as | Value | Rule |
|---|---|---|
| Verified principal | **RM265,000.00** (as of the last allocation / lender figure) | ledger 2310-01 only. Never reduced by an unallocated payment. |
| Payments waiting for split | RM1,300.00 | 9200 for this loan |
| Remaining loan balance (provisional) | **RM263,700.00 – RM265,000.00** | between "all of it was principal" and "none of it was" |
| Debt totals / liabilities | RM265,000.00 | verified principal (+ accrued due); the provisional range is shown beside it, never substituted |
| Net worth | −261,300.00, **provisional**, range −261,300.00 … −260,000.00 | 9200 is suspense: **not an asset, not an investment, not spendable**. Base NW already reflects the cash having left. |

- With **accrued interest/profit** (verified S3c), first accrue `Dr 5940 475 / Cr 2311-01 Accrued profit due 475`. The allocation then reads `Dr 2311-01 475 · Dr 2310-01 825 / Cr 9200 1300`.
- Fees and arrears go to 5930/5990 lines in the same allocation.
- A later correction of an allocation is another reclassification. The T14a cash line is never touched.

**Loan figures kept distinct (conventional and Islamic):**

| Figure | Where |
|---|---|
| Principal outstanding (economic principal) | ledger 23x0-xx |
| Accrued interest/profit due | ledger 23x1-xx |
| Payments awaiting allocation | ledger 9200 (per loan) |
| Unbilled charges | `reported_figure` (memo) |
| Contractual payment obligation / outstanding selling price (Islamic) | `reported_figure` (memo); Phase 4 contract terms |
| Unearned profit, ibra' | memo (Phase 4 `islamic_financing_terms`) |
| Lender-reported outstanding (dated) | `reported_figure` |
| Settlement / redemption amount (dated quote) | `reported_figure` |

Differences between the ledger and lender figures are shown and explained, never plugged (AQ-04).

### T18 Payslip with payroll-recovered employer advance (verified S4)
Gross 5,000; EPF 550; SOCSO 24.75; EIS 9.90; PCB 120; advance recovery 200 → net 4,095.35.
Breakdown reclassification adds `Dr 2370 Employer advance +200.00`, which reduces the liability. It is not an expense. Statutory deductions sit in 5800 and are not personal consumption (spending stays 0 in S4).

### T19 Payslip revision / salary adjustment
- A revised payslip for the **same period** posts a reversal of the previous *breakdown* journal (non-cash) plus the new breakdown, under one `correction_group_id`. The deposit is untouched and income is counted once (INV-07).
- Arrears for an earlier period paid in this month's payslip go to **4170 Arrears in this period**. They don't reopen the earlier period.

### T20 EPF reconciliation against an official balance (verified S4)
After three payslips with EPF tracking off, 1410 = 1,650 (employee contributions only, "unverified"). You enable tracking and enter the official statement as of 31 Dec: balance 30,000. **The difference (28,350) is never posted automatically.** Each explaining item needs either a supporting document or your explicit confirmation of the figure. In this example the statement itself shows: opening 1 Oct 26,400, employer contributions 3 × 650, dividend 0.
```
Dr 1410 EPF   +1950.00   Cr 4700 Employer retirement contribution (non-cash)  −1950.00
Dr 1410 EPF  +26400.00   Cr 3100 Opening balances (pre-Finsight EPF)          −26400.00
```
- 1410 = 30,000 = official, so the account is **verified** as of 31 Dec. Contributions already posted are **not** re-posted: the official balance is compared, never added.
- Dividends: `Dr 1410 / Cr 4330`. Akaun Fleksibel withdrawal: `Dr 1100-xx / Cr 1410`.
- Allowed explanations (each evidenced or user-confirmed): employer contributions, dividends (`Dr 1410 / Cr 4330`), withdrawals (`Dr 1100-xx / Cr 1410`), transfers in/out (e.g. between EPF accounts, or to/from another fund), pre-Finsight opening balance (**only** if the statement shows it or you confirm it), and other legitimate adjustments with a stated reason.
- Any **unexplained remainder** is kept as a memo "unreconciled difference" (reported figure vs ledger). Nothing is posted for it, and EPF stays **unverified** until the difference is zero or you post an explicitly labelled adjustment (AQ-04). Verified in S4b.
- Take-home cash stays 12,486.05 (Σ deposits), and 4700 is excluded from income.

### T15 Opening balance — onboarding
- Asset: `Dr 1100-01 +X / Cr 3100 −X`
- Liability: `Dr 3100 +Y / Cr 2100-01 −Y`

### T16 Reversal (user voids an entry)
Mirror of every line, `reverses_journal_id` set. Once statement matching exists (Phase 2), reversing a reconciled cash line is blocked. Use reclassification instead.

### T17 Reconciliation adjustment — AQ-04
`Dr/Cr <account> / Cr/Dr 3200`. Posted only by explicit user action, with a mandatory reason, and always shown on its own report line.

## 5. Credit card balance model — kept separate on purpose

Five different "how much do I owe" figures exist. Finsight stores or derives each one separately and never substitutes one for another.

| Figure | Definition | Source | Stored where |
|---|---|---|---|
| **Ledger current outstanding** | −balance(card ledger account) as of today. Includes purchases after the statement date. | ledger | derived |
| **Issuer-reported current outstanding** | Balance shown by the bank app or statement on a given date | user/statement | `card_cycle.issuer_current_outstanding` + `_as_of` (optional) |
| **Statement balance** | Amount on the latest statement for that cycle | verified statement or manual entry | `card_cycle.statement_balance` |
| **Minimum due** | Issuer's stated minimum for the cycle (authoritative, BR-CC-05) | verified statement or manual entry | `card_cycle.minimum_due` |
| **Remaining due** (statement) | `max(0, statement_balance − payments_since_statement)` | derived | view `card_cycle_status` |
| **Remaining minimum due** | `max(0, minimum_due − payments_since_statement)` | derived | view |
| **Planned repayment(s)** | What the user intends to pay, from which account, when | user | `planned_payment` (not ledger) |
| **Estimated statutory minimum** | Only for cycles with no statement yet (Phase 4) | rules | `card_minimum_estimate` (separate table; never written into `card_cycle`) |

- `payments_since_statement` = Σ postings on the card account with `line_role = cash_movement` from transaction kind `card_repayment`, dated after `statement_date` and on or before today. Refunds and other credits are shown separately as `credits_since_statement`. Whether they reduce "remaining due" depends on the issuer profile (default: not counted, conservative).
- Ledger vs issuer gaps are shown ("ledger RM1,240 · bank says RM1,262 on 30 Oct — RM22 not yet recorded"), never auto-plugged (AQ-04).
- **Payment allocation to cycles (CR-001):** each card repayment is allocated to statement cycles in `card_payment_allocation(card_cycle_id, posting_id, amount)`.
  - Default rule: **oldest open cycle first**, where a cycle is "open" from its statement date until its remaining due = 0. Within a cycle, the minimum is covered first, then the balance.
  - Payments before any statement exists stay unallocated and appear as "credit towards next statement".
  - You can override an allocation; overrides are recorded.
  - This is cycle-level allocation only. Issuer item-level allocation (BNM PD 13.4: cash advance first) is taken from statements in Phase 2+, never simulated.
- **Statement components (optional manual entry):** `card_cycle_component` lines (purchases, cash advances, fees, interest, instalments billed, payments, credits, adjustments). Phase 2 validates them against printed subtotals (FR-IMP-08b).
- **History:** every cycle is kept. An edit to a verified cycle creates a `card_cycle_revision`; past cycles are never overwritten.
- **Reported figures:** bank-reported current outstanding and any other issuer/lender number live in the generic `reported_figure` table (account, kind, amount, as_of, source), shared with loans and EPF.
- **Instalments (Phase 4, designed now):** `instalment_billing(plan_id, instalment_no, card_cycle_id)` is UNIQUE. A billed instalment is already inside the card's statement balance/minimum, so the debt calendar and commitments totals take the card payable **once** and never add billed instalments again (BR-CC-09).

## 6. Report definitions (Phase 1) — `reports/rules.py`

| Figure | Definition |
|---|---|
| **Cash & bank** | Σ balances of liquid assets (1100/1150/1200), all funds |
| **Spendable cash** | Σ liquid asset balances with **fund = free** (Phase 4 also subtracts `reserved`) |
| **Set aside** | split by fund kind: owned earmarks · held for others · unresolved |
| **Card outstanding** | Σ ledger current outstanding across 2100 leaves (plus statement/minimum per card if cycles are entered) |
| **Total owed** | Σ liability balances (2xxx), shown positive |
| **Net worth** | Σ assets − Σ liabilities (suspense excluded). Provisional if 9100 or 9200 ≠ 0. Range = [NW − |9100|, NW + 9200] (§3.1) |
| **Income (period)** | Σ income account credits in period **excluding 4700**; 4199 shown as "net, unverified" |
| **Personal spending (period)** | Σ expense postings 5100–5599 in period. Statutory (5800) and financing (5900) are shown as separate blocks. |
| **Gross merchant spending (period)** | Σ `transaction_event.gross_amount` for purchase events (spend, shared_purchase, fund_spend on behalf, bnpl_purchase), by merchant and instrument. **Not** derived from expense postings (CR-006). |
| **Reimbursements** | per portion: reimbursable · reimbursed (Σ settlements) · still owed ("Someone still owes me") |
| **Monthly debt service** | Σ financing settlements in period: card repayments, loan payments (allocated + awaiting allocation), BNPL instalments |
| **Monthly bank cash outflow** | Σ `cash_movement` credits on liquid accounts, own-account transfers and reloads eliminated |
| **Subscriptions / contractual repayments** | from commitments (design/commitments.md §6), each computed once from its own timing role |
| **Cash in/out (period)** | Σ `cash_movement` postings on liquid accounts, with own-account transfers eliminated (both legs liquid) |

**Why double counting can't happen (by construction):**

| Risk | Guard |
|---|---|
| eWallet reload counted as spending | Reload template has **no expense line**. Spending reads only expense accounts. |
| Card repayment counted as spending | Repayment template = liability ↔ asset only |
| Own-account transfer counted twice in cash flow | One journal, both legs liquid → eliminated in consolidated cash flow; Phase 3 matching **merges** the two imported statement lines into one journal |
| Reimbursement counted as income | Reimbursements credit 1310 (asset), never 4xxx |
| Shared purchase inflating my spending | Only my share hits expense; others' shares go to 1310 |
| Salary counted twice (payslip + deposit) | One `income_record` per (source, pay period) — UNIQUE. Payslip after deposit = non-cash reclassification that **clears** 4199; payslip before deposit = 1320 cleared by the deposit (INV-07) |
| Financing repayment counted as spending | Principal → liability; only interest/profit → 5940; unknown split → 9200, never spending or principal |
| Subscription on card counted twice in cash flow | commitments create no postings (INV-10); via-card occurrences have no cash_out; cash leaves via the card payable only (commitments.md §6) |
| Gross RM60 lost when only RM12 is personal | event gross + portions (INV-11) |
| EPF official balance duplicating contributions | official balance compared, not posted; only explained differences posted (T20) |
| Employer EPF counted as income/cash | 4700 is excluded from every income/cash/affordability figure; only posted if tracking on |
| Earmarked / third-party / unresolved money spent twice | Fund tags + F2/F3 rules; spendable reads free fund only |
| Statement line imported twice (Phase 2) | `statement_line.posting_id` UNIQUE; import idempotency key = (account, statement period, file hash) |

## 7. Invariants (checked in DB and/or property tests)

| ID | Invariant | Enforcement |
|---|---|---|
| INV-01 | Σ posting.amount per journal = 0, ≥ 2 postings | deferred constraint trigger + Python validation |
| INV-02 | Imports idempotent | Phase 2 (unique keys) |
| INV-03 | No double-counted consumption | templates + property tests over random event streams |
| INV-04 | No double-counted liabilities | templates + property tests |
| INV-05 | Every reported figure traceable to postings | reports return `posting_ids` drill-down; test asserts recomputation |
| INV-06 | Accounting, personal-economic and cash views reconcile | property test: Δcash = Σ cash_movement; Δnet worth = income − expense (+ suspense delta) |
| INV-07 | Salary counted once | UNIQUE income_record (source, period) + property test |
| INV-08 | Posted entries never mutated | triggers reject UPDATE/DELETE on `journal`, `posting` |
| INV-09a | Classification-only journals (classify, reclassification, recategorise, fund movement, loan allocation, salary breakdown, EPF reconciliation) contain no `cash_movement` lines and leave every liquid balance unchanged | service validation + property test |
| INV-09b | A `statement_reconciled` cash posting can't be reversed **on its own**. It can be changed only through the **controlled correction workflow**:<br>(1) **Wrong match** → unmatch and rematch; the posting is kept and only the evidence rows change.<br>(2) **Wrong import/extraction** → you flag the statement line with a reason; Finsight posts the reversal **and** the corrected replacement in one correction group, then appends evidence `superseded` / `statement_reconciled` (corrected).<br>(3) The account must re-reconcile to the statement balance before the correction is accepted.<br>Originals, reasons and evidence history stay visible. Counter-side reclassification never needs this workflow. | service check + `correction_group_id`; S5b |
| INV-09c | Reversal of an `unverified_manual`/`user_confirmed` cash entry is a full mirror journal with a reason; balances change accordingly; original stays visible; a journal can be reversed once | UNIQUE `reverses_journal_id` + audit; S5 |
| INV-10 | Commitments, candidates, occurrences and links never create or alter postings | module boundary (`commitments` has no ledger write access) + test |
| INV-11 | Purchase event gross = Σ portions = the payment-instrument credit amount | service validation + S1 |
| INV-12 | Loan principal decreases only via an allocated principal amount (T14/T14b), never from a raw payment | template rules + S3 |
| INV-F | Fund rules F1–F5 | ledger.service validation + property tests |
