# Phase 1 — API Design

> **Revision 1.1 (G1 review):** partial classification and spending while unresolved; loan payments awaiting allocation; event portions and reimbursement settlements; card payment allocation, components and history; reported figures; EPF reconciliation; cash evidence confirmation; Phase 1 manual commitments; Phase 3 discovery endpoints (contract reserved).

- Base path `/api/v1`, served by FastAPI and reached through the web app's same-origin proxy.
- JSON in and out. **Money is always a decimal string** (`"1234.50"`).
- Dates are ISO `YYYY-MM-DD` (MYT business dates); timestamps are ISO-8601 UTC.
- The OpenAPI 3.1 spec is generated from code and is the contract; the web client is generated from it.

## 1. Cross-cutting

| Concern | Rule |
|---|---|
| Auth | Every route except `POST /auth/login`, `GET /auth/csrf` and `GET /health` requires a valid session cookie `finsight_session` (HttpOnly, Secure, SameSite=Lax, Path=/). Missing or invalid → `401`. |
| CSRF | Every non-GET request needs header `X-CSRF-Token` equal to the `finsight_csrf` cookie (double-submit, HMAC-signed, bound to the session) **and** an `Origin` matching `FINSIGHT_PUBLIC_BASE_URL`. Else `403 csrf_failed`. GET is side-effect free. |
| Errors | `application/problem+json`: `{type, title, status, code, detail, errors?[{field, code, message}]}`. Stable codes, e.g. `journal_unbalanced`, `fund_overdrawn`, `period_duplicate`, `account_archived`, `validation_failed`, `locked_out`. |
| Pagination | Cursor-based: `?limit=50&cursor=…` → `{items, next_cursor}` |
| Idempotency | Write endpoints accept `Idempotency-Key` (UUID). The same key + same body returns the original response (stored 24 h), which protects against double-submit duplicates. |
| Headers | `Cache-Control: no-store` on all API responses; security headers per NFR-SEC-08 |
| Explainability | Every computed figure includes `explain: {formula, posting_ids?, inputs}` or an `explain_url` (FR-UI-08, INV-05) |

## 2. Endpoints

### Auth & session — FR-AUTH
| Method | Path | Purpose |
|---|---|---|
| GET | `/auth/csrf` | Issue/refresh the CSRF cookie |
| POST | `/auth/login` | `{password}` → 204 + session cookie; rotates the session ID. Throttled: `429 locked_out` with `retry_after`. |
| POST | `/auth/logout` | Revoke the session |
| GET | `/auth/session` | `{authenticated, expires_at}` |

There is **no API to change the password**. It's done on the server: `finsight set-password` (FR-AUTH-03).

### Health
`GET /health` → `{status:"ok", db:"ok", migrations:"current"}` (no data).

### Onboarding & settings — FR-ONB, FR-PER
| Method | Path | Purpose |
|---|---|---|
| GET | `/onboarding` | Steps with status + completeness indicators |
| PUT | `/onboarding/{step}` | `{status: done\|skipped\|pending}` |
| GET / PATCH | `/settings` | `reporting_period`, locale, `card_remaining_due_counts_credits`, `ai_enabled` (read-only `false` in Ph 1) |
| GET | `/institutions` | Seeded list (`?kind=bank`) |

### Financial accounts — FR-ACC
| Method | Path | Purpose |
|---|---|---|
| GET | `/accounts` | List with balances: `{id, kind, nickname, institution, masked_number, balance, spendable_balance?, funds_breakdown?, archived}` |
| POST | `/accounts` | Create: `{kind, institution_id, nickname, masked_number?, opening_balance?, opening_date?, card?:{credit_limit, statement_day, due_day, is_islamic}}`. Creates the backing ledger leaf and, if given, a T15 opening journal. |
| GET | `/accounts/{id}` | Detail + balance by fund |
| PATCH | `/accounts/{id}` | Nickname, masked number, card profile fields, archive (only if balance = 0 or user confirms; never deletes) |
| GET | `/accounts/{id}/ledger` | Postings for the account with running balance, `?from&to&fund` |

### Transactions — FR-TXN, FR-CC-01/02, FR-INC-02 (manual events → journals)
`POST /transactions` takes a **discriminated union on `kind`**. The server picks the template (accounting-model §4), builds and posts the journal, and returns `{event, journal, balances_after}`.

| `kind` | Body (essentials) | Template |
|---|---|---|
| `spend` | `{date, amount, from_account_id, category_code, category_tag?, description, counterparty_id?, fund_id?}` | T01 |
| `refund` | `{date, amount, to_account_id, category_code, description, original_event_id?}` | T02 |
| `transfer` | `{date, amount, from_account_id, to_account_id, fund_id?}` | T03 |
| `ewallet_reload` | `{date, amount, ewallet_account_id, funding_account_id, fee?}` (funding = card or bank) | T04 / T03 |
| `card_repayment` | `{date, amount, card_account_id, from_account_id, card_cycle_id?, planned_payment_id?}` | T05 |
| `shared_purchase` | `{date, total, merchant, paid_from_account_id, category_code, my_share, others:[{counterparty_id, amount}]}` (Σ = total). Response includes `portions[]` with ids. | T06 + event portions |
| `reimbursement_received` | `{date, amount, to_account_id, counterparty_id, settles?:[{portion_id, amount}]}`. If `settles` is omitted, the person's open portions are settled oldest first. Overpayment → `422 exceeds_outstanding`. | T07 + `reimbursement_settlement` |
| `money_received_unknown` | `{date, amount, to_account_id, from_counterparty_id?, note}` | T08 (creates `unresolved` fund) |
| `income_other` | `{date, amount, to_account_id, income_code, description}` | 4xxx |
| `loan_repayment` | `{date, amount, loan_account_id, from_account_id, split?:{principal, interest_profit, accrued?, fees?}}`. Split present (must sum to amount) → T14. **Split absent → T14a (9200 awaiting allocation)**; principal unchanged. | T14 / T14a |
| `opening_balance` | `{date, account_id, amount}` | T15 |

| Method | Path | Purpose |
|---|---|---|
| POST | `/transactions` | Record an event (above) |
| GET | `/transactions` | List `?from&to&account_id&kind&category&q&cursor` |
| GET | `/transactions/{id}` | Event + journal lines + explanation |
| POST | `/transactions/{id}/reverse` | `{reason}` → T16 reversal journal; the original stays visible, marked "reversed" |
| POST | `/transactions/{id}/recategorise` | `{category_code, category_tag?}` → reclassification journal (expense ↔ expense) |
| POST | `/transactions/{id}/confirm` | Mark cash lines `user_confirmed` ("I checked this against my bank app") — appends `posting_evidence` |
| GET | `/transactions/{id}/history` | All linked journals by role (primary, classification, allocation, correction, settlement) |

### Funds (earmarks / held / unresolved) — FR-PASS-07/08, AQ-06
| Method | Path | Purpose |
|---|---|---|
| GET | `/funds?status=open` | `{id, kind, label, counterparty, cash_balance, offset_balance, accounts:[…]}` |
| POST | `/funds/{id}/classify` | Unresolved only: `{amount (≤ unresolved balance; default all), as: held_for_others\|owned_gift_earmarked\|owned_gift_free\|income\|loan\|reimbursement, counterparty_id?, purpose_label?, income_code?, loan_account_id?, outflow_treatment?:[{posting_id, as: on_behalf\|my_expense, category_code?}]}` → T09 journal (partial allowed; prior outflows reclassified per §3.3). The bank line is untouched. |
| POST | `/funds/{id}/spend` | `{date, amount, from_account_id, category_code?, description, merchant?}` → T10 (held: liability ↓; owned: expense). For an **unresolved** fund → T08b (nature decided at classification). |
| POST | `/funds/{id}/release` | Owned earmark → free (fund movement) |
| POST | `/funds/{id}/return` | Held → `{date, amount, from_account_id}` (cash out, liability ↓) |
| POST | `/funds/earmark` | Set aside my own free money: `{account_id, amount, label}` (fund movement free → owned_earmark) |

### Reimbursements — FR-SHARE-03/05
| Method | Path | Purpose |
|---|---|---|
| GET | `/reimbursements?status=open` | Per person and per purchase: `{counterparty, event (merchant, date, gross), portion_amount, settled, outstanding}` ("Someone still owes me") |

### Loans & reported figures — CR-003
| Method | Path | Purpose |
|---|---|---|
| GET | `/loans/{account_id}` | `{principal_outstanding, accrued_due, awaiting_allocation, provisional, reported:{lender_outstanding?, settlement_quote?, contractual_obligation?, unbilled_charges?}, gaps[]}` — each figure separate |
| POST | `/loans/{account_id}/allocations` | `{payment_posting_ids[], principal, interest_profit, accrued?, fees?}` (Σ = payments) → T14b; `cash_lines_touched: 0` |
| POST | `/loans/{account_id}/accruals` | `{date, amount}` → accrue interest/profit due (2311) |
| POST / GET | `/accounts/{id}/reported-figures` | Record or list bank/lender/EPF-stated figures (never posted) |

### Retirement — B4
| Method | Path | Purpose |
|---|---|---|
| GET | `/retirement/epf` | `{ledger_balance, verified_as_of?, last_official:{amount, as_of}, gap, tracking_enabled}` |
| POST | `/retirement/epf/reconcile` | `{official_balance, as_of, explained:[{kind: employer_contributions\|dividend\|withdrawal\|transfer_in\|transfer_out\|pre_finsight_opening\|other_adjustment, amount, date, evidence: {document_id?\|statement_reference?\|user_confirmed: true}, reason?}]}` → T20 journals for explained items only (each needs evidence or explicit confirmation, else `422 evidence_required`); the unexplained remainder is returned as a memo difference, never posted |

### Income — FR-INC-01/02/20, FR-PER-02
| Method | Path | Purpose |
|---|---|---|
| GET / POST / PATCH | `/income-sources` | Source incl. `payday_rule` (nullable), `worker_status`, `skbbk_participation` (effective-dated via `/income-sources/{id}/status`) |
| POST | `/income-records` | Manual salary: `{income_source_id, pay_period_start, pay_period_end, deposit:{account_id, date, amount}?, breakdown?:{earnings[], employee_deductions[], employer_contributions[]}}`. **409 `period_duplicate`** if the period already exists (INV-07). Net only → T11. Breakdown + deposit → T11 + T12 (or a single combined journal). Breakdown without deposit → T13 payslip leg. |
| PATCH | `/income-records/{id}/breakdown` | Add or replace the breakdown later → non-cash reclassification (T12/T18). Replacing an existing breakdown = revision (T19: reverse old breakdown + new, same correction group). Response proves `cash_lines_touched: 0` and `income_counted_once: true`. Lines may include `advance_recovery` (→ liability), `zakat`, `skbbk`. |
| POST | `/income-records/{id}/link-deposit` | `{journal_id}` of an existing deposit → clears 1320 or rebinds 4199 (no new cash line) |
| GET | `/income-records?source_id&year` | List with net/gross/deductions |

### Credit cards — designed for FR-CC-03/13 (manual cycle entry in Phase 1 only if CR-001 is accepted)
| Method | Path | Purpose |
|---|---|---|
| GET | `/cards` | Per card: `{ledger_current_outstanding, credit_limit, utilisation, latest_cycle:{statement_date, due_date, statement_balance, minimum_due, remaining_due, remaining_minimum_due, payments_since_statement, credits_since_statement, planned_total, planned_shortfall_vs_minimum, source, verified}, issuer_current_outstanding?:{amount, as_of}}` — **each figure separate, each with `explain`** |
| POST | `/cards/{id}/cycles` | Manual cycle: `{statement_date, due_date, statement_balance, minimum_due, previous_balance?}` (`source=manual`, `verified=false`) |
| PATCH | `/cards/{id}/cycles/{cycle_id}` | Edit while unverified |
| POST | `/cards/{id}/issuer-outstanding` | `{amount, as_of}` → `reported_figure(kind=current_outstanding)`; compared to ledger, never plugged |
| GET | `/cards/{id}/cycles` | Full cycle history (incl. revisions) |
| PUT | `/cards/{id}/cycles/{cycle_id}/components` | Optional statement components |
| GET / PUT | `/cards/{id}/allocations` | Repayment → cycle allocations (default oldest open cycle; user override recorded) |
| POST / PATCH / DELETE | `/cards/{id}/cycles/{cycle_id}/planned-payments[/{pid}]` | Planned repayments (not ledger; DELETE allowed because these are plans) |

### Commitments — Phase 1 manual (CR-005); Phase 3 discovery
| Method | Path | Phase | Purpose |
|---|---|---|---|
| GET / POST | `/commitments` | 1 | List/create: `{kind, label, provider, funding_account_id, settlement_path, cadence, due_rule, amount_kind, expected_amount?, amount_min?, amount_max?, start_date, end_date?, financing_account_id?, total_payments?}`. **Never posts to the ledger.** |
| PATCH | `/commitments/{id}` | 1 | Edit (amount/cadence changes create a new `commitment_version`); `status`: active/paused/completed/cancelled |
| GET | `/commitments/{id}/occurrences` | 1 | Expected occurrences with status and linked payments |
| POST / DELETE | `/commitments/occurrences/{oid}/links` | 1 | `{posting_id, amount, link_kind}`: link an actual payment/charge (partial, multiple allowed) |
| GET | `/commitments/upcoming?days=30` | 1 | Confirmed commitments only: due date, expected amount, settlement path (e.g. "Netflix RM55 · on AMEX — paid when AMEX bill is paid") |
| GET | `/commitments/candidates?status=new` | 3 | Discovered commitments with evidence, cadence, typical amount, variability, first/last seen, estimated next, evidence quality, matching existing commitment, missing info |
| POST | `/commitments/candidates/{id}/actions` | 3 | `{action: confirm\|edit_confirm\|merge\|one_time\|habit\|dismiss\|ignore_merchant\|ignore_pattern\|request_review, …}` |
| GET | `/spending-habits` | 3 | Recurring discretionary spending (never in commitment totals) |
| GET | `/commitments/alerts` | 3 | Price increases, missed charges (complete coverage only), data gaps, completions, extra charges |

### Reports — FR-UI dashboard basics, FR-PER
| Method | Path | Purpose |
|---|---|---|
| GET | `/reports/position?as_of=` | **My Money:** `{cash_and_bank, spendable_cash, set_aside:{owned_earmarks, held_for_others, unresolved}, card_outstanding, debts, holding_for_others, someone_owes_me, retirement_epf:{amount, verified, verified_as_of}, net_worth:{amount, provisional, unresolved_amount, awaiting_allocation_amount, range:[lo,hi]}, completeness:[…]}` |
| GET | `/reports/period?period=calendar\|salary_cycle&anchor=YYYY-MM` | `{period, income:{gross_known, take_home, net_unverified}, personal_spending_total, personal_spending_by_category[], gross_merchant_spending:{total, by_merchant[], by_instrument[]}, reimbursements:{reimbursable, reimbursed, outstanding}, statutory_total, financing_costs_total, debt_service_total, bank_cash_out, bank_cash_in}`. `salary_cycle` without a configured payday → `409 payday_not_configured` (FR-PER-02) |
| GET | `/ledger/accounts` | Chart of accounts tree with balances (advanced view) |
| GET | `/ledger/journals/{id}` | Journal + lines + links (reverses / corrects / correction group) |

## 3. Example — eWallet reload (AT-01)

```http
POST /api/v1/transactions
X-CSRF-Token: …
Idempotency-Key: 0192f0a2-…

{"kind":"ewallet_reload","date":"2026-10-10","amount":"200.00",
 "ewallet_account_id":"…tng","funding_account_id":"…amex"}
```
```json
201
{"event":{"id":"…","kind":"ewallet_reload","amount":"200.00"},
 "journal":{"id":"…","lines":[
   {"account":"1200-01 Touch 'n Go","amount":"200.00","line_role":"cash_movement"},
   {"account":"2100-01 Maybank AMEX","amount":"-200.00","line_role":"cash_movement"}]},
 "balances_after":{"…tng":"200.00","…amex":{"outstanding":"200.00"}},
 "effects":{"spending":"0.00","cash_and_bank":"200.00","total_owed":"200.00"}}
```

## 4. CLI (server-side)
| Command | Purpose |
|---|---|
| `finsight set-password` | Prompts twice (no echo), stores the Argon2id hash, increments `password_version` (kills all sessions), writes an audit event |
| `finsight migrate` | Run Alembic migrations |
| `finsight seed` | Chart of accounts + institutions (idempotent) |
| `finsight check` | Verify invariants on the live DB (balanced journals, fund rules, immutability triggers present) — read-only |
