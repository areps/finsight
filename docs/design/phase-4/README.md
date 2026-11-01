# Phase 4 design note: cards, instalments, loans, BNPL, debt calendar

**Status:** implemented under owner-authorised gate waiver 2026-11-01. No G1 approval, no G2 sign-off and no G3
acceptance is recorded by this note. Phase 1 G3 owner acceptance is still pending. Evidence: `docs/qa/evidence/phase-4/`.

## Scope (SRS §5 row 4, Must only)
FR-CC-03..08/10/11/13/14, FR-INST-01..05, FR-LOAN-01..11/13/15/18, FR-IMP-16 (partly), FR-BNPL-01..05,
FR-COM-18/19 (Phase 4 part), FR-REC-03..07, FR-SHARE-06/07, FR-INC-14 (unchanged: tracking already existed in Phase 1/2).
No runtime AI. Migration `0201` is additive and grants the new tables to `finsight_app`.

## Rules the code follows
1. **Only `ledger.service` writes journals.** New modules call `transactions.record_event` / `tx.charge`.
2. **Reported figures are compared, never posted.** Lender quotes, contractual obligation, unearned profit and ibra'
   are memo; a gap to the ledger is shown with what could explain it, never plugged.
3. **Commitments never post (INV-10).** Contract schedules create commitment occurrences (`amount_basis='contract'`)
   through `loans/contracts.py`; the commitment engine skips regenerating them.
4. **Unknowns stay unknown.** No provider fee, rate or contract structure is assumed. Computed schedules are labelled
   estimates and cannot overwrite a lender's own schedule.

## Accounting treatments
| Event | Journal | Not |
|---|---|---|
| EPP/IPP on an existing purchase | none (purchase already on the card) | no second expense or liability |
| Billing an instalment | none (inside card payable) | interest/fees only posted on request, once |
| Cash instalment | Dr bank, Cr card | not income |
| Balance transfer | Dr other card/BNPL, Cr this card; fee = card fee 5920 | not spending |
| ABC | none; plan limited to balance and card limit | no expense |
| Loan disbursement | Dr bank/asset (net), Dr 5990 (upfront fees), Cr loan principal (gross) | not income |
| Payroll-deducted loan repayment | payslip deduction Dr 9200 (ref loan) | not expense; principal falls only on allocation (INV-12) |
| BNPL purchase | Dr spending (full price), Dr 5950 fee, Cr BNPL liability, Cr source (down payment) | |
| BNPL instalment, bank | Dr BNPL, Cr bank | no expense |
| BNPL instalment, card | Dr BNPL, Cr card | no second expense (FR-BNPL-05) |
| ASB distribution reinvested | Dr ASB asset, Cr 4320 | no cash |

## Credit cards (BNM PD 19 Dec 2025)
Card rules are rows of the effective-dated register (`card.*`, all [O], source = the BNM PD, effective 2025-12-19).
Estimated minimum = ceil(5% x (outstanding - unbilled plan principal)) + next EPP/IPP/BTP instalment per plan + ABC
instalment, capped at outstanding, always labelled Estimate. Excluding unbilled plan principal from the 5% base is how
double counting is avoided; issuers differ here (BR-CC-05 'V'), so the components are shown. The statement figure
always wins; a kept estimate records the variance when the statement arrives. Actual payable / estimate / planned are
three separate fields. A plan is billed at most once per cycle (unique plan+cycle, plan+no.).
Credit float = card debt, cash explicitly reserved (planning record), unfunded exposure, % backed, % of last recorded
net salary, 6-month trend. Reimbursements raise cash but are reserved only if the optional rule is on (default off,
reversible).

## Loans
`loan_terms` holds contract facts; ledger principal/accrued stay in the existing leaves. Islamic ledger liability =
economic principal + accrued profit due. Property/ASB values are separate labelled estimates; equity = value - secured
debt. The dashboard excludes memo figures.

## Debt calendar
Reads commitment occurrences and card payables. One line per card per statement; instalments inside it are listed as
memo; card-charged and payroll-deducted items are memo, not bank cash. Running cash before next payday gives shortfalls.

## Known gaps
FR-REC-01/02 (detection) belong to Phase 3 discovery. FR-LOAN-12 (refinance, restructure) and FR-LOAN-14 (floating
rate repricing) are Should and not built. Property/ASB estimates are not part of the net-worth headline. Detected plans
need the owner to confirm principal and interest. Instalment lines on an imported statement are not auto-linked to
plans (import is Phase 2 code).
