# Finsight — Phase 4.5 (CR-009) implementation & verification report

| | |
|---|---|
| Date | 2026-11-02 |
| Scope | CR-009 AI setup & entry assistant. Design: `docs/design/phase-4-5/README.md` (G1 approved by the owner 2026-11-02, with mandatory safeguards) |
| Commits | `98f170f` feature, `5158ddb` tests + UAT fix (plus docs commits) |
| Verification | `make verify` on `5158ddb`: **all checks passed**. Evidence: `docs/qa/evidence/phase-4-5/` |
| Gates | Phase 4.5 G2/G3 **not requested, not recorded**. Phase 3/4 acceptance stays separate. |

## Results

| Check | Result |
|---|---|
| Backend tests (incl. Hypothesis at 100 examples) | **252 passed** |
| Browser UAT (Playwright, phases 1–4.5) | **42/42 passed**, including UAT-P45-01..03 |
| Money-module coverage (gate ≥95%, now including `assistant/`, `bnpl/`, `instalments/`, `debtcal/`) | **95%** |
| All backend / routers | 89% / 82% |
| Ruff, tsc, production build, bandit, pip-audit, pnpm audit, migrations up/down/up, OCR, S1–S8, secrets scan | pass |

## Evidence kinds (kept separate)

- **Mocked AI:** every assistant test uses a scripted provider. The Claude adapter is tested against a fake client: text and tool-call parsing, and a network error → `ai_unavailable` with nothing saved.
- **Live Claude:** **not run.** It needs the owner's key and AI switched on. This is still waiver **W-P2-08**.

## Safeguards → tests

| Owner safeguard | Test(s) |
|---|---|
| Proposals only; Claude never writes | `test_invalid_ai_output_becomes_an_unconfirmable_card_and_saves_nothing` + the property test (the ledger moves only via confirmed drafts) |
| Strict versioned schemas, server-side | Same test (bad cents, unknown tool, extra field, owner-only field stripped); `test_stale_and_conflicting_drafts_are_rejected` (schema version) |
| Existing domain services and invariants | Every confirm test ends with `run_checks == []`; journals tagged `source='assistant'` |
| Idempotent; double-click, retry and concurrency | `test_confirm_twice_is_idempotent`, `test_concurrent_confirms_create_exactly_one_record` (4 threads → 1 account), API test with an Idempotency-Key replay |
| Revalidate at confirm; reject stale or conflicting | `test_stale_and_conflicting_drafts_are_rejected` (archived account, same-name account, old schema), dependency test, `test_duplicate_guard_and_owner_override` |
| Decimal MYR; nothing invented | Schema tests; `test_missing_opening_balance_is_never_invented`; loan payment → 9200, never split |
| Preview: gross, personal expense, accounts, liabilities, receivables | Card→TNG reload (RM200 gross, RM0 personal, eWallet +200, card owed +200); ZUS RM60/12/48 receivable; BNPL RM300 owed |
| Immutable audit linked to the proposal | `test_confirmation_audit_is_immutable_and_survives_deleting_the_conversation` (no UPDATE grant **and** trigger) |
| Shared monthly cap, server-side | `test_chat_tokens_count_against_the_shared_monthly_cap` |
| AI off / no key: zero calls; manual flows usable | `test_ai_off_means_zero_calls_and_nothing_stored` (socket guard), API test, UAT-P45-01 |
| No leakage; minimum context; prompt injection | `test_secrets_are_never_stored_or_sent`, `test_only_minimum_context_is_sent`; owner-only fields can't be set by Claude |
| Failed writes | `test_failed_write_saves_nothing` |
| Canonical examples | Card→TNG reload (expense 0), card repayment (no new expense), ZUS shared (personal 12), BNPL purchase once, loan payment awaiting allocation, unknown money → suspense |

## Defects found during the build (fixed)

1. The secret scrubber corrupted account UUIDs in drafts (digit runs read as card numbers). Valid UUIDs are now references and never scrubbed.
2. An audit keyword clash made every confirm fail.
3. A UAT locator picked the wrong element. The app was correct.
4. The coverage gate failed (94%) because the income-source, commitment and BNPL-plan confirm paths and the Claude adapter had no tests. Tests were added (95%).

## Not done / limits (honest)

- **Not available through chat in 4.5:** loan contract terms (rates, tenure, Islamic figures) and EPP/instalment plans. The assistant creates the loan *account*; terms stay in the Loans and Instalments screens. Reason: these need figures that must never be inferred.
- **Invalid AI output** is shown as a card. It is not retried automatically with Claude; the owner rephrases.
- **Live Claude conversation:** not tested (W-P2-08).
- **Still open from Phase 3/4, not affected by this work:** AT-43 (BNPL charge also imported as a card row), FR-LOAN-07/09 (property/ASB equity not in net worth).
