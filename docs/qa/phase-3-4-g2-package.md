# Finsight — Phases 3 & 4: G2 package (for owner decision)

| | |
|---|---|
| Date | 2026-11-03 |
| Built under | Owner-authorised gate waiver (2026-11-01). This waived the per-phase G1 and the G3 ordering. It is **not** acceptance. |
| Requested | **Conditional G2** for Phases 3 and 4. G3 follows your hands-on check (checklist below). |
| Detail | Per-requirement status: `docs/qa/phase-3-4-status.md`. Designs: `docs/design/phase-3/README.md`, `docs/design/phase-4/README.md` |
| Verification | `make verify` on `4666342` (Phases 1–4.5 combined, plus the two gap fixes and the new parsers): **all checks passed**. 265 backend tests (Hypothesis at 100); UAT 42/42; money modules 95% (gate ≥95%); all backend 89%; routers 82%. Evidence: `docs/qa/evidence/phase-3-4/`. Real samples: 6 documents, all ready, 0 AI calls (`docs/qa/evidence/phase-2/real-samples.txt`). |

## What changed since the merge

| Item | Status |
|---|---|
| **AT-43**: a BNPL row on an imported card or bank statement | **Closed**. It is proposed as settling the matching due instalment. Without a match it is never defaulted to spending. An instalment already paid by card is matched, not reposted (`test_bnpl_card_import.py`). |
| **FR-LOAN-07/09**: property / ASB in net worth | **Closed**. There is a separate "including estimated values" figure, labelled Estimate, per asset (value, as-of, secured debt, equity). The recorded net worth and spendable cash are unchanged (`test_net_worth_estimates.py`). |
| Money-coverage gate | Now includes every Phase 3/4/4.5 money module (spending, matching, discovery, BNPL, instalments, debt calendar, assistant). Kept at ≥95%. |
| Owner samples (2026-11-03) | Maybank 2 Cards (AMEX + Mastercard) parsed per card, and the employer payslip parser was built. All checks pass on the real documents with 0 AI calls. (These are Phase 2 items W-P2-04/07, listed here for completeness.) |

## Proposed G2 conditions (open items, each with a target)

| ID | Item | Proposed disposition | Target |
|---|---|---|---|
| C-34-1 | FR-SPEND-02: no sub-categories or custom categories | Accept for now; add via change control if wanted | Phase 5 |
| C-34-2 | FR-MATCH-04/05/09 partial: many-transfers ↔ one entry; EPP conversion / salary-advance matching; split / link-multiple actions | Track | Phase 5 |
| C-34-3 | FR-INC-16/17 partial: salary ↔ deposit for rows not yet posted only; expected net salary not computed | Track; affects forecasting | Phase 5 (forecasting) |
| C-34-4 | FR-COM-15 not built: billing-date drift and extra-charge detection | Track | Phase 5 (insights) |
| C-34-5 | FR-COM-18 partial: early settlement and late-fee reconciliation | Track, together with C-34-7 | Phase 5 |
| C-34-6 | FR-LOAN-04/08 partial: housing redraw / extra principal; ASBF units held and takaful | Track | Phase 5 |
| C-34-7 | FR-LOAN-12 (refinance / restructure), FR-LOAN-14 (floating-rate repricing), AT-44 (early settlement) not built | Track | Phase 5 |
| C-34-8 | FR-INC-14 (Phase 4 part): EPF Persaraan / Sejahtera / Fleksibel split | Track | Phase 5 |
| C-34-9 | Card-minimum estimate assumption: the 5% base **excludes unbilled instalment principal**, to avoid double counting (BR-CC-05 "V"; issuers differ) | **Owner to confirm or change** | Before G3 |
| C-34-10 | FR-COM-13 (AI hook for discovery) not built; AI stays off | Accept | Phase 5 |

None of these affects ledger correctness. Every `make verify` keeps the ledger invariants, reconciliation, dedupe, the AI-off path and the security baseline.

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

Reply with **approve / approve with changes / reject** for G2, plus your answer on C-34-9. G3 is recorded only when you say so after the checklist.
