# Phase 5 — design note (G1), slice 5a: everyday decisions

| | |
|---|---|
| Status | **G1 APPROVED by the owner 2026-11-04.** Slice 5a implemented the same day. |
| Baseline | `baseline-p34-g2` (verified). SRS v0.6 Phase 5 row; no SRS changes. |
| Principle | Deterministic engine computes every figure (AI off = fully usable). Every figure is labelled **Confirmed / Estimate / Candidate** (FR-COM-25), and never invents salary, rates or dates. |

## Slices (in order; each one its own G1 → build → verify → owner check)

| Slice | What you get | Requirements |
|---|---|---|
| **5a — Everyday decisions** (this note) | "Am I OK until payday?", "Can I afford this?", a 60-day balance forecast, debt service, health metrics, salary dashboard, a 30-second home screen | FR-CF-07..12, FR-CF-14, FR-INC-17 (closes C-34-3), FR-COM-25, FR-CC-09, FR-BNPL-06, FR-HEALTH-01/02, FR-INC-18, FR-SAV-03, FR-UI-04/05, FR-REV-02 |
| 5b — Plans and habits | Budgets (card/BNPL consume at purchase), savings goals and sinking funds, behaviour insights, gentle alerts, monthly/quarterly/annual reviews, scenarios | FR-BUD-01..04, FR-SAV-01, FR-SPEND-06, FR-ALERT-01..03, FR-REV-01, FR-PER-05, FR-CF-13 |
| 5c — Ask Your Money (needs AI on) | Analyst and coach, explanations of computed insights, debt Q&A, improvement simulator | FR-AI-01..04, 06..10 |
| 5d — Optional | Tax-relief / zakat / annual tax estimate, export & re-import, as-of view | FR-TAX-01..03 (C), FR-DATA-05, FR-LED-09 |

C-34-1..8 and C-34-10 stay open with their closure criteria, and are taken into the slice they belong to only by owner decision.

## 5a design

1. **Expected net cash salary (FR-INC-17, FR-CF-14).**
   - Computed from confirmed payslips and matched deposits only: the median of the last 3 net deposits per income source, payday from the confirmed rule.
   - No history means no expected salary. Forecasts then say "salary not included", never a guess. Gross is never used.
2. **Forecast engine (FR-CF-07/08/09/11, FR-COM-25, FR-BNPL-06).**
   - Daily projected liquid balance for 60 days, built from:
     - opening spendable cash;
     - expected salary (Estimate);
     - card payables (actual statement → estimate → your planned payment: one figure per cycle, never also its billed instalments);
     - loan / BNPL / commitment occurrences (Confirmed);
     - expected reimbursements (only those you mark as expected);
     - an essentials allowance (median of your last 3 months' essential spending, Estimate).
   - Candidates are listed, never totalled. BNPL paid by card is subtracted once (in the card bill).
   - Two lines: **confirmed only** and **with estimates**.
3. **Decision answers (FR-CF-10/12).**
   - **Until payday:** money after confirmed commitments; safe-to-spend per day; shortfall date and amount if any.
   - **Can I afford it:** amount + payment method (cash / card / BNPL / EPP) → effect on the forecast line. Card: lands in next month's bill. BNPL/EPP: the schedule. Shows the lowest projected balance and whether it goes below your buffer.
4. **Debt service and minimum-only (FR-CF-11, FR-CC-09).**
   - All liabilities' next-30-day payments, as % of expected net salary.
   - Minimum-only card scenario: months to clear and interest cost, using the card's own rate when known. Otherwise it's labelled an illustration using the BNM tier rate, with the source shown.
5. **Health metrics (FR-HEALTH-01/02, FR-SAV-03).**
   - Liquid net position, spendable after reserves, credit-float coverage, unfunded card exposure, debt-service ratio, months of essentials covered.
   - Property/ASB equity is excluded from emergency cash.
   - A monthly snapshot is kept for history. If data is incomplete the metric says so (FR-REV-02).
6. **Salary dashboard (FR-INC-18).** Gross, employee deductions, net, employer contributions (not cash), and effective deduction %, per payslip month.
7. **Home screen (FR-UI-04/05).**
   - Answers first, in a 30-second read: Spendable · Until payday · Next 30 days due · Health.
   - Debt doesn't dominate. Every figure links to its source.

**Tests:** canonical scenarios:
- salary once;
- card float;
- BNPL via card subtracted once;
- shortfall detection;
- no salary history → no guess;
- candidates not totalled.

Plus property tests (forecast = ledger opening + listed flows exactly), UAT for the home screen and the affordability check, and `make verify`.

**Not in 5a:** budgets, goals, alerts, AI, tax, export (later slices).

## Owner G1 decisions (2026-11-04)

1. Order **5a → 5b → 5c → 5d**.
2. **60-day** horizon. **Buffer RM500** by default, configurable in Settings; RM0 is allowed when chosen.
3. Typical essentials: **with-estimates view only**, as the median of the last **three complete** months. Shown as unavailable (never estimated) with fewer reliable months.
4. **5c** includes attachment-enabled analysis: PDFs, statements, payslips, images and spreadsheets via the existing extraction pipeline. Explicit consent is required before document contents go to Anthropic. AI analyses and proposes; it never modifies the ledger.

**5a rules as built:**
- All future income is labelled **Projected income**. Salary needs **3 months of net pay matched to a bank deposit**; with fewer, no salary is projected.
- Safe-to-spend uses spendable cash only. It excludes held, earmarked and unresolved money and unused credit, and subtracts committed payments before payday and the buffer.
- The committed view never includes income or estimated spending.
- Card purchases, card-funded bills, BNPL via card and EPP instalments are paid inside the card bill, once. Unbilled plan principal is never treated as due.
- Essentials exclude commitment-linked payments, confirmed own-account movements and reversals.
- "Can I afford this?" shows the effect on cash now, available credit, liabilities, repayments and both forecast lines, with a non-guaranteed verdict.
- A bill for a statement whose date has passed but isn't imported yet is still forecast.
