# Finsight — Phase 1 Formal Code Review

| | |
|---|---|
| Date | 2026-11-01 |
| Reviewer | Independent review agent (separate context; did not write the code; read-only review) |
| Scope | `apps/api` (all modules, migrations, triggers), `apps/web` money paths; against SRS v0.6, accounting-model v1.1, CLAUDE.md |
| Condition | Owner condition 1 for Phase 2 feature work (conditional G2, 2026-11-01) |
| Result | 19 findings: 2 Sev-1, 6 Sev-2, 11 Sev-3. **All Sev-1 and Sev-2 fixed, each with a regression test** (`tests/test_review_regressions.py`, tagged `CR-Fn`). Sev-3: 8 fixed, 3 accepted/deferred (below). |

The reviewer found one main root cause: `reverse_event` mirrored an event's journals but did not update the bookkeeping
that depends on them (paybacks, set-aside money status, pay records, loan allocations). Nothing that read those
records checked whether the event had been reversed. Phase 1 tests had only reversed simple events.

## Findings and disposition

| ID | Sev | Finding (reviewer, confirmed) | Fix | Regression test |
|---|---|---|---|---|
| CR-F1 | **1** | Reversing a payback left the purchase showing as settled; the purchase could then never be reversed | Settlements count only while their payback journal is unreversed (`settled_amount`); the purchase is blocked only by *live* paybacks | `test_reversed_payback_reopens_what_is_owed` |
| CR-F2 | **1** | Reversing a loan payment that had already been split left principal reduced by money never paid; 9200 went negative | Reversal refused (`loan_payment_allocated`) until the breakdown is reversed | `test_allocated_loan_payment_cannot_be_reversed_until_breakdown_is` |
| CR-F3 | 2 | Reversing a salary after a payslip revision either failed (409) or brought back the superseded payslip; the pay record blocked re-entry | Only *live* journals are reversed. Provisional deposit: the deposit and its breakdown are reversed together and the record is removed. Payslip-first: only the deposit is reversed and the latest payslip is kept. A payslip can't be reversed while its deposit is linked | `test_reverse_salary_after_payslip_revision_provisional_path`, `test_reverse_deposit_after_payslip_first_revision_keeps_latest_payslip`, `test_payslip_cannot_be_reversed_while_its_deposit_is_linked` |
| CR-F4 | 2 | A reversed transaction could be recategorised, leaving negative category spending | Refused (`already_reversed`) | `test_reversed_transaction_cannot_be_recategorised` |
| CR-F5 | 2 | Paybacks were accepted against reversed purchases, giving a negative receivable | Reversed purchases are excluded; a payback is also checked against the 1310 balance for that person | `test_payback_against_reversed_purchase_is_refused` |
| CR-F6 | 2 | Unresolved money stayed "resolved" (hidden, unclassifiable) after a reversal restored it; outflows from reversed classifications stayed used | Fund status follows its balances in both directions; reversed classifications release their outflows | `test_reversed_classification_reopens_unresolved_money` |
| CR-F7 | 2 | Period report counted reversed salaries (take-home) and reversed repayments (debt service) | Both excluded | `test_period_report_ignores_reversed_salary_and_repayments` |
| CR-F8 | 2 | Cash flow dropped transfer/top-up fees | Net liquid movement per journal; a reversal cancels its original's flow | `test_transfer_fee_stays_in_cash_flow` |
| CR-F9 | 3 | INV-09a guarded only the `cash_movement` role, so another role on a bank account could move cash | Python and PostgreSQL (migration `0004`) now allow only fund-movement lines on liquid accounts in classification journals | `test_classification_journal_cannot_move_cash_with_another_role`, `test_db_refuses_liquid_reclassification_line` |
| CR-F10 | 3 | Read-then-write races (double click) could overdraw a fund, drive 9200 negative or over-settle a portion | Row locks (`SELECT … FOR UPDATE`) on the fund, loan, person and account; advisory lock per idempotency key | — (concurrency, not unit-testable here) |
| CR-F11 | 3 | Fund money could be spent or returned from an account that didn't hold it | Amount checked against that account's tagged cash | `test_fund_money_spent_only_from_the_account_holding_it` |
| CR-F12 | 3 | Card "remaining due" with the credits option on could count reversals; the global setting `card_remaining_due_counts_credits` is never read | **Deferred to Phase 2** (statement import rewrites card-cycle inputs). The option is off by default, so the default figures are unaffected | — |
| CR-F13 | 3 | Huge money input (`1e30`) caused a 500 | Bounded to NUMERIC(18,2); `InvalidOperation` mapped to 422 | `test_absurd_money_is_a_validation_error_not_a_crash` |
| CR-F14 | 3 | Settings PATCH stored `"false"` as a truthy string (would post employer EPF) | Typed validation per key | `test_boolean_settings_reject_strings` |
| CR-F15 | 3 | `/api/docs` and `/api/openapi.json` reachable without login | Disabled | `test_api_schema_not_published_without_login` |
| CR-F16 | 3 | Behind the Next.js proxy every request has the proxy's IP, so per-IP lockout is effectively global; anyone who can reach the login page can lock the owner out for 15 min | **Accepted** for a single-user personal app; the lockout still blocks guessing. Revisit only if the owner exposes the app publicly (trusted `X-Forwarded-For`) | — |
| CR-F17 | 3 | A non-UUID `Idempotency-Key` was silently ignored; concurrent duplicates gave a 500; only `/transactions` is idempotent | The key must be a UUID (422 otherwise) and same-key requests are serialised. **Deferred:** idempotency on other write endpoints (Phase 2 import endpoints get it by design) | `test_idempotency_key_must_be_a_uuid` |
| CR-F18 | 3 | A payslip revision without a deposit created a second payslip event | Revisions stay on the original payslip event | inside `test_reverse_deposit_after_payslip_first_revision_keeps_latest_payslip` |
| CR-F19 | 3 | Minor items: journals posted together tied on `posted_at`; commitment occurrences stayed "paid" after their payment was reversed; card-cycle routes ignored `card_id`; refunds could post to loan/property accounts | Ordering by (`posted_at`, `id`); occurrence status recomputed on reversal; the statement must belong to the card; refunds only to payment instruments | `test_reversed_payment_no_longer_marks_commitment_paid`, `test_statement_must_belong_to_the_card_in_the_url`, `test_refund_only_to_a_payment_instrument` |

## Residual risk accepted

These checks are not enforced by the database:
- F2/F3 (a fund is never overdrawn, and its cash equals its offset) are checked in Python.
- `9200 ≥ 0` per loan is checked in Python.
- A journal with zero postings would pass the triggers.

All three are re-checked by the Hypothesis property suite and by `finsight check`. They don't need DB triggers for
a single-user app.

## Areas the reviewer confirmed correct

- Decimal end to end; no floats in any money path.
- Immutability, enforced by triggers plus REVOKE.
- A journal can be reversed only once.
- Salary is counted once. Employee EPF goes to an asset, PCB to an expense, and employer EPF is non-cash.
- 9200 requires a loan reference.
- Net worth and its provisional range follow accounting-model §3.1.
- Server sessions with idle and absolute expiry.
- Password-version invalidation.
- HMAC CSRF plus an Origin check.
- No CORS.
- Parameterised SQL.
