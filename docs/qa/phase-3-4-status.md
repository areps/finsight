# Finsight — Phase 3 & 4 status (implemented under owner-authorised gate waiver)

| | |
|---|---|
| Date | 2026-11-02 |
| Authority | Owner instruction 2026-11-01: "skip all my manual tests … finish up till Phase 4". This **waives** the per-phase G1 design approval and the G3 order for Phases 3–4. It is **not** acceptance. |
| Gates | Phase 1 G3 owner acceptance **pending**. Phase 2 G2 conditional (owner). Phase 3/4 G2 and G3: **not requested, not recorded**. Nothing is signed on the owner's behalf. |
| Verification | `make verify` on merge commit `d8f97a6` (Phases 1–4 combined): **all checks passed**. 228 backend tests; UAT 39/39; money modules 95% (gate ≥95%, now covering the Phase 3/4 money modules too); all backend 89%; routers 82%. Evidence in `docs/qa/evidence/phase-4/`. |
| Design notes | `docs/design/phase-3/README.md`, `docs/design/phase-4/README.md` |

## Phase 3 — spending, cash flow, matching, commitment discovery

| Status | Requirements |
|---|---|
| Done | FR-TXN-04, 05; FR-SPEND-01, 03, 04, 05, 07, 08, 09, 10; FR-SAV-02; FR-CF-01..06; FR-MATCH-01, 02, 03 (deterministic), 06, 07, 08, 10, 11; FR-SHARE-01..05; FR-PASS-03, 04; FR-COM-02, 04..12, 14, 16, 17, 20..22, 24, 26; AT-09, 137..144, 147, 155, 157, 159, 161, 162 |
| Partial | FR-SPEND-02 (no sub/custom categories); FR-MATCH-04 (1 receipt ↔ many shares only); FR-MATCH-05 (EPP conversion and salary advance missing; salary ↔ deposit only for unposted rows); FR-MATCH-09 (confirm/reject only); FR-INC-16 (same); FR-INC-17 / FR-PER-03 (payday detect→suggest only, expected net salary not computed); FR-COM-18 (early settlement / late-fee reconciliation) |
| Not done | FR-COM-13 (AI hook; off anyway), FR-COM-15 (billing-date drift / extra-charge detection) |

## Phase 4 — cards, instalments, loans, BNPL, debt calendar

| Status | Requirements |
|---|---|
| Done | FR-CC-03..08, 10 (verified minimum wins; estimate labelled, never 5 %-only), 11 (8 `card.*` rules, [O], BNM PD 2025-12-19), 12, 13, 14; FR-INST-01..05; FR-LOAN-01..03, 05, 06, 10, 11, 13, 15, 18; FR-IMP-16; FR-BNPL-01..05; FR-COM-18 (contract part), 19; FR-REC-03..07; FR-SHARE-06, 07; AT-10, 11, 31..42, 110, 113..116, 123, 136, 148, 158, 160, 163, 164 |
| Partial | FR-LOAN-04 (no redraw / extra-principal tracking); FR-LOAN-07/09 (property/ASB equity shown on Loans, not in the net-worth headline); FR-LOAN-08 (no units held / takaful); FR-INC-14 Ph4 (no Persaraan/Sejahtera/Fleksibel split); AT-43 (no detection of a BNPL charge also imported as a card row) |
| Not done | FR-LOAN-12 (refinance/restructure), FR-LOAN-14 (floating-rate repricing), AT-44 (early settlement fees/rebates); FR-REC-01/02 are covered by Phase 3 discovery, not separately |
| Assumption to confirm | Estimated card minimum: the 5 % base **excludes unbilled instalment principal** (to avoid double counting). BR-CC-05 is marked V and issuers differ; components are shown in the UI. |

## Defects found and fixed tonight (lead)

- `uat.sh`: the worker was killed by its subshell's PID, so orphaned workers kept claiming UAT jobs. Fixed (`72b23b9`), plus a regression in that fix (`7778559`) and a bounded health wait.
- Money-coverage gate only measured Phase 1 modules. It now includes the Phase 3/4 money modules, and tests were added to keep it ≥95% (`938e088`, `dd3bc7f`).

## Explicitly open — not approved by any later decision (owner instruction 2026-11-02)

| Item | Gap |
|---|---|
| AT-43 BNPL ↔ card double counting | **Closed 2026-11-03.** A BNPL provider's row on an imported card/bank statement is proposed as settling the matching due instalment (`bnpl_instalment`, via `bnpl.pay_instalment`). Without a match it is never defaulted to spending. An instalment already paid by card is matched, not reposted. Tests: `test_bnpl_card_import.py`. |
| FR-LOAN-07 / FR-LOAN-09 net worth | **Closed 2026-11-03.** The position report and dashboard show "net worth including estimated property / ASB values", labelled Estimate, per asset (value, as-of, secured debt, equity). The recorded net worth and spendable cash are unchanged. Test: `test_net_worth_estimates.py`. |
