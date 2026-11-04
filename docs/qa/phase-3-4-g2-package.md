# Finsight — Phases 3 & 4: G2 package (for owner decision)

| | |
|---|---|
| Date | 2026-11-03 |
| Built under | Owner-authorised gate waiver (2026-11-01). This waived the per-phase G1 and the G3 ordering. It is **not** acceptance. |
| Status | **G2 conditionally approved by the owner 2026-11-04** (approved with changes). **G3 not recorded.** |
| Detail | Per-requirement status: `docs/qa/phase-3-4-status.md`. Designs: `docs/design/phase-3/README.md`, `docs/design/phase-4/README.md` |
| Verification | `make verify` on `4666342` (Phases 1–4.5 combined, plus the two gap fixes and the new parsers): **all checks passed**. 265 backend tests (Hypothesis at 100); UAT 42/42; money modules 95% (gate ≥95%); all backend 89%; routers 82%. Evidence: `docs/qa/evidence/phase-3-4/`. Real samples: 6 documents, all ready, 0 AI calls (`docs/qa/evidence/phase-2/real-samples.txt`). |

## What changed since the merge

| Item | Status |
|---|---|
| **AT-43**: a BNPL row on an imported card or bank statement | **Closed**. It is proposed as settling the matching due instalment. Without a match it is never defaulted to spending. An instalment already paid by card is matched, not reposted (`test_bnpl_card_import.py`). |
| **FR-LOAN-07/09**: property / ASB in net worth | **Closed**. There is a separate "including estimated values" figure, labelled Estimate, per asset (value, as-of, secured debt, equity). The recorded net worth and spendable cash are unchanged (`test_net_worth_estimates.py`). |
| Money-coverage gate | Now includes every Phase 3/4/4.5 money module (spending, matching, discovery, BNPL, instalments, debt calendar, assistant). Kept at ≥95%. |
| Owner samples (2026-11-03) | Maybank 2 Cards (AMEX + Mastercard) parsed per card, and the employer payslip parser was built. All checks pass on the real documents with 0 AI calls. (These are Phase 2 items W-P2-04/07, listed here for completeness.) |

## G2 decision (owner, 2026-11-04): **APPROVED WITH CHANGES — conditional**

The owner's required checks were run and the evidence is below. G3 owner acceptance is **not** recorded. Real-document parser support stays dependent on owner-verified extraction accuracy: reconciliation alone is not proof.

### Required checks: evidence

| Check | Result | Tests |
|---|---|---|
| **C-34-9 card minimum.** The printed minimum always wins. Without one, only a labelled Estimate is shown. Issuer-specific, effective-dated rule (`card.min_repayment.<ISSUER>`) when loaded, else the BNM baseline, stated on the estimate. Billed instalments are never in both the 5% base and the instalment amount. Arrears (the last statement's unpaid minimum after its due date) are added once and taken out of the base. Over-limit amount and minimum floor are applied **only** from a loaded issuer rule; without one, the over-limit amount is shown but not added. The breakdown and the rule used are kept with each estimate. | **Met.** No issuer rule is loaded yet (no official issuer terms), so every estimate currently says "BNM baseline". | `test_card_minimum_c349.py` (6), `test_phase4.py` minimum tests |
| **AT-43 BNPL ↔ card.** A RM100 instalment charged to the card gives BNPL −100, card +100, personal expense +0. Direct bank repayment gives BNPL −100, bank −100, card unchanged. Unmatched provider row: never defaulted to spending. Same file again: refused. Overlapping re-download: the row becomes a duplicate (evidence only) and the instalment is settled once. Matching an already-recorded instalment: both liabilities stay exactly as they were. | **Met** | `test_bnpl_card_import.py` (7) |
| **FR-LOAN-07/09 estimated net worth.** RM10,000 cash, RM270,000 housing debt, RM300,000 valuation gives **RM40,000** estimated net worth. This holds whether the property was recorded at no cost or at RM350,000 cost: the secured debt is deducted once, and equity per asset is display only. Recorded net worth and spendable cash are unchanged and shown separately. | **Met** | `test_net_worth_estimates.py` (3) |

### Deferred items: tracked, not resolved

The accounting column says only what has been demonstrated. Ledger invariants (balanced, immutable, no double counting in the cases tested) are verified by every `make verify`. These items can still leave reports, matching or forecasts **incomplete** where stated.

| ID | Requirement | Precise limitation | Accounting / reporting effect (as demonstrated) | Phase 5 closure criteria |
|---|---|---|---|---|
| C-34-1 | FR-SPEND-02 | No sub-categories; no custom categories | Spending is reported at the existing category level only. Ledger unaffected. | Owner can create sub/custom categories; reports roll up; recategorisation tests |
| C-34-2 | FR-MATCH-04 / 05 / 09 | No many-transfers ↔ one-entry matching. No EPP-conversion or salary-advance matching. Only confirm/reject (no split / link-multiple). | Unmatched own-account movements stay in Unmatched Money and may show as spending until the owner reclassifies them manually. **Not shown to be harmless:** spending reports can be overstated until resolved. | Many-to-one matching with tolerance; EPP conversion and salary-advance relationship types; split and link-multiple actions; property tests (no double count, cash unchanged) |
| C-34-3 | FR-INC-16 / 17 | Salary ↔ deposit suggestion only for statement rows not yet posted. Expected net cash salary is not computed. | A deposit already posted as other income needs a manual correction, or salary may be counted as other income. Forecasts can't use expected net salary. | Suggestion for posted rows via the correction workflow; expected net salary from payslip history; AT for salary-counted-once on posted rows |
| C-34-4 | FR-COM-15 | No billing-date drift or unexpected extra-charge detection | Changed or extra subscription charges are not flagged. Spending is still recorded correctly from the transactions. | Drift and extra-charge rules with evidence; candidate review; tests |
| C-34-5 | FR-COM-18 | No early-settlement or late-fee reconciliation for contract commitments | Commitment occurrences may stay "open" after an early settlement, which can overstate upcoming payments. Ledger unaffected. | Early settlement closes remaining occurrences; late fee is linked; tests |
| C-34-6 | FR-LOAN-04 / 08 | No housing redraw or extra-principal tracking. No ASBF units held or takaful. | A redraw or extra payment must be entered manually as a loan payment and allocation. Without allocation it sits in 9200 *awaiting allocation*, never principal (INV-12). | Redraw and extra-principal flows; ASBF units and takaful fields; tests |
| C-34-7 | FR-LOAN-12 / 14, AT-44 | Refinance / restructure, floating-rate repricing and early-settlement fees / rebates are not built | Refinancing must be entered as a new loan plus a manual payoff. The schedule doesn't reprice. Early-settlement rebates and ibra' must be entered manually. **Not shown to be harmless:** schedules and payoff projections can be wrong after such events. | Refinance flow (old loan settled, new loan created, fees as financing cost); rate-change repricing; early-settlement calculation; AT-44 |
| C-34-8 | FR-INC-14 (Phase 4 part) | No EPF Persaraan / Sejahtera / Fleksibel split | Employee EPF is posted to `Asset:Retirement:EPF` in total. The split isn't shown. | Account split per KWSP rules (effective-dated, [O] source); reconciliation tests |
| C-34-9 | FR-CC-10 / 11 | — | **Met 2026-11-04** (above). Issuer rules are loaded only from official issuer terms; none yet. | Load an issuer rule when its official terms are provided |
| C-34-10 | FR-COM-13 | No AI hook for commitment discovery (AI off) | None; discovery is deterministic | Optional; AI-assisted naming behind the AI gate |

## Hands-on checklist for G3 (about 20 minutes, http://localhost:3000)

Use made-up amounts, or your real ones. Each line is one thing to look at.

1. **Spending** (`/spending`): pick a month. Gross vs your spending, top categories and merchants, essential vs discretionary. Savings transfers are not counted as spending.
2. **Cash flow** (`/cash-flow`): opening + in − out = closing. Transfers between your own accounts cancel out. Reimbursements are shown separately.
3. **Unmatched money** (`/unmatched`): create a RM300 "transfer to CIMB" spend plus a RM300 unknown receipt in CIMB. A suggestion appears; confirm it. Your spending drops by RM300; cash is unchanged.
4. **Commitments → Discovered**: after three monthly Netflix charges, a candidate appears. Confirm it; nothing is posted.
5. **Cards** (`/cards`): minimum payment shows "Estimate" unless the statement printed it. The credit-float panel shows how much of your card spending is backed by cash. (Check item C-34-9.)
6. **Instalment plans** (`/instalments`): RM2,400 over 12 months. The purchase is counted once; billed and unbilled amounts are shown.
7. **BNPL** (`/bnpl`): a RM300 Atome plan in 3 parts. Pay one instalment by card: no second expense. Then import a card statement containing that Atome row: it is matched, not added.
8. **Loans** (`/loans`): an Islamic home financing shows the separate figures, with gaps shown and not adjusted. Add a property valuation: the dashboard shows "net worth including estimated values", labelled Estimate.
9. **Debt calendar** (`/debt-calendar`): upcoming payments, totals, and cash after payments.
10. **Statements** (`/imports`): upload your Maybank 2 Cards statement. Each row shows its card (AMEX or Mastercard); the per-card check passes.

G3 is recorded only when the owner says so, after the checklist.
