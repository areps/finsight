# Finsight — Commitments & Automatic Commitment Discovery

| | |
|---|---|
| Version | 1.0-draft (G1 review, CR-004/CR-005) |
| Phases | **Ph 1** manual commitments (lightweight) · **Ph 3** deterministic discovery + review · **Ph 4** financing contracts & schedules · **Ph 5** forecasting |
| SRS | FR-COM-01..30 (new), FR-REC (superseded where overlapping) |

## 1. Core principle

> **A commitment is a planning and contractual record. A payment is a ledger transaction. They are linked, never merged.**

- Discovering, confirming or editing a commitment **never creates a journal** (INV-10).
- Postings come only from real financial events: a charge on a statement, a bank debit, a payroll deduction.
- A commitment *links to* the postings that settle or charge it, and *expects* future occurrences for planning.
- A candidate is metadata until you confirm it.

## 2. What counts as what (FR-COM-05)

| Class | Example | Is it a commitment? | Reported as |
|---|---|---|---|
| Contractual financing | Housing loan, ASBF, SLoan, Atome 3-part plan, EPP | yes, with a schedule | Debt service |
| Subscription | Netflix, Spotify, Claude | yes (cancellable) | Subscriptions |
| Recurring bill (variable) | Maxis, TNB, Air Selangor, Unifi | yes, amount range | Bills |
| Insurance/takaful | Monthly takaful | yes | Bills (insurance) |
| Recurring spending habit | ZUS Coffee every Monday | **no**: a *habit* record | Spending habits |
| Internal transfer / repayment | Maybank → TNG reload, card repayment | **no**: excluded from detection | — |
| Ambiguous merchant | "SHOPEE" debits | not until evidence says so | Review |

A repeated pattern alone never proves a contractual obligation.

## 3. Data model

```
commitment ──< commitment_version          (effective-dated amount / cadence / due-day changes)
    │  ├──< commitment_occurrence          (expected instances: due date, expected amount, n-of-N)
    │  │        └──< commitment_payment_link >── posting   (actual settlement/charge postings; many-to-many)
    │  └──< commitment_evidence >── posting | statement_line | document
    │
commitment_candidate ──< commitment_evidence
    │  (status: new → confirmed→commitment | merged→commitment | one_time | habit | dismissed | ignored)
    └── detection_rule (rule code + version that raised it)

pattern_suppression   (user "ignore this merchant/pattern", "it's a habit", "one-time")
spending_habit        (confirmed habits for habit reporting; never in commitment totals)
merchant_alias        (normalisation: raw description → merchant key)
```

### 3.1 Tables

```sql
commitment (                                   -- Phase 1 (manual) · Phase 3 (from candidates)
  id uuid pk,
  kind text not null check (kind in ('subscription','recurring_bill','insurance','bank_financing',
        'non_bank_financing','bnpl_plan','card_instalment','payroll_deduction','other_scheduled')),
  label text not null,                         -- "Netflix Premium"
  provider_counterparty_id uuid references counterparty,
  status text not null check (status in ('active','paused','completed','cancelled')),
  funding_account_id uuid references financial_account,     -- payment method (AMEX, Maybank, TNG, payroll)
  settlement_path text not null check (settlement_path in
        ('direct_cash','via_card','via_ewallet','via_bnpl','payroll_deduction')),
  financing_account_id uuid references financial_account,   -- liability account for loans/BNPL/EPP (Ph 4 detail)
  start_date date, end_date date,
  amount_kind text not null check (amount_kind in ('fixed','variable','schedule')),
  original_principal numeric(18,2),            -- only from evidence (document/user); never inferred
  total_payments integer,                      -- N of N, only from evidence
  source text not null check (source in ('manual','discovered')),
  origin_candidate_id uuid references commitment_candidate,
  last_verified_at timestamptz,
  completeness jsonb not null default '{}'     -- which fields are known / missing / estimated
)

commitment_version (                           -- price increases, cadence/due-day changes
  id uuid pk, commitment_id uuid references commitment,
  effective_from date not null,
  cadence text not null,                       -- 'weekly'|'fortnightly'|'monthly'|'quarterly'|'annual'|'schedule'
  interval_count smallint not null default 1,
  due_day smallint, due_rule jsonb,            -- e.g. {"day":1} or {"weekday":"MON"}
  expected_amount numeric(18,2), amount_min numeric(18,2), amount_max numeric(18,2),
  reason text,                                 -- 'created'|'price_change'|'user_edit'|'contract_update'
  unique (commitment_id, effective_from)
)

commitment_occurrence (                        -- expected instances (generated for a horizon, default 12 months)
  id uuid pk, commitment_id uuid references commitment,
  due_date date not null, sequence_no integer, sequence_total integer,   -- "2 of 3" only if evidenced
  expected_amount numeric(18,2), amount_basis text check (amount_basis in ('contract','fixed','estimate')),
  status text not null check (status in ('expected','matched','partially_paid','paid','overdue',
        'data_gap','skipped','waived','cancelled')),
  card_cycle_id uuid references card_cycle,    -- set when a via_card charge falls inside a statement cycle
  unique (commitment_id, due_date, sequence_no)
)

commitment_payment_link (                      -- many-to-many, partial amounts
  id uuid pk, occurrence_id uuid references commitment_occurrence,
  posting_id uuid not null references posting, -- the charge (via card) or the cash settlement posting
  amount numeric(18,2) not null check (amount > 0),
  link_kind text check (link_kind in ('charge','payment','fee','refund','early_settlement')),
  linked_by text check (linked_by in ('user','auto_strong','auto_rule')),
  unique (occurrence_id, posting_id)
)
-- Σ links per posting ≤ |posting.amount|; Σ links per occurrence vs expected → paid/partially_paid

commitment_candidate (                         -- Phase 3
  id uuid pk,
  fingerprint text not null unique,            -- merchant_key|account_family|cadence|amount_band → no re-raising
  proposed_kind text, proposed_label text, provider_counterparty_id uuid,
  cadence text, typical_amount numeric(18,2), amount_min numeric(18,2), amount_max numeric(18,2),
  first_seen date, last_seen date, occurrences_seen integer, estimated_next date,
  evidence_quality text check (evidence_quality in ('strong','moderate','weak')),
  missing_info jsonb,                          -- ['total_principal','remaining_instalments','due_dates',…]
  matched_commitment_id uuid references commitment,   -- "this looks like your existing X"
  status text not null check (status in ('new','under_review','confirmed','merged','one_time',
        'habit','dismissed','ignored')),
  resolved_commitment_id uuid references commitment,
  detection_rule_code text not null, detection_rule_version integer not null,
  created_at timestamptz, resolved_at timestamptz
)

commitment_evidence (
  id uuid pk,
  candidate_id uuid references commitment_candidate, commitment_id uuid references commitment,
  posting_id uuid references posting, statement_line_id uuid, document_id uuid,   -- Ph 2 tables
  evidence_kind text check (evidence_kind in ('recurring_match','instalment_reference','biller_code',
        'known_subscription_merchant','document_term','user_statement','ai_suggestion')),
  extracted jsonb,                             -- e.g. {"n":1,"N":3,"provider":"ATOME"}
  weight numeric(4,2),
  check (candidate_id is not null or commitment_id is not null)
)

detection_rule (code text, version integer, kind text, params jsonb, enabled boolean,
                primary key (code, version))   -- rule logic lives in code; params/version in table

pattern_suppression (id uuid pk, fingerprint text, merchant_key text,
  action text check (action in ('ignore_merchant','ignore_pattern','habit','one_time')), created_at)

spending_habit (id uuid pk, merchant_key text, label text, cadence text, typical_amount numeric(18,2),
  category_code text, status text check (status in ('active','ended')), origin_candidate_id uuid)

merchant_alias (pattern text, merchant_key text, display_name text, category_code text,
  is_known_subscription boolean, is_known_biller boolean, source text)   -- seeded + user-learned
```

### 3.2 How the model supports each requirement

| Need | Supported by |
|---|---|
| Deterministic detection | `detection_rule` (versioned) + `merchant_alias`; every candidate records the rule code/version that raised it |
| Candidate review | `commitment_candidate` + `commitment_evidence` (each matching posting shown) |
| Confirmed commitments | `commitment` + `commitment_version` |
| Payment tracking | `commitment_occurrence` + `commitment_payment_link` (partial, multiple, one-to-many) |
| Contractual obligations | `kind` financing + `financing_account_id` + Ph 4 `loan_contract`/`bnpl_plan` schedules generating occurrences with `amount_basis='contract'` |
| Statement provenance | evidence → `statement_line_id` / `document_id` (Ph 2) |
| Amount changes | new `commitment_version` (reason `price_change`) |
| Lifecycle | `commitment.status` + candidate status + occurrence status |
| Cash-flow forecasts | occurrences × `settlement_path` × card-cycle inclusion (§6) |
| No duplicate liabilities/expenses | INV-10 (no postings from commitments); links reference existing postings; `card_cycle_id` inclusion rule |

## 4. Deterministic discovery engine (Phase 3, no AI required)

Runs after every import and on demand. It's pure functions over postings and statement lines, with every decision recorded.

**Step 1 — Normalise.**
- Raw description → `merchant_key` via `merchant_alias` patterns.
- Strip reference numbers, dates, branch/location codes and card suffixes. Examples: "NETFLIX.COM 866-579 SG" → `netflix`; "ZUS COFFEE KLCC" → `zus_coffee`.

**Step 2 — Exclude non-commitment flows.**
- Leave out internal transfers, eWallet reloads, card repayments, reimbursements, unresolved/held fund movements and refunds. These are identified by journal kind and line role, not by description.

**Step 3 — Match to existing commitments first (FR-COM-09, no duplicates).**
- For each new charge or payment posting, look for an active commitment occurrence with: same merchant key or provider; same funding-account family; amount within range (fixed ±1%, variable within [min×0.7, max×1.5]); date within the due window (monthly ±5 days; weekly ±2; annual ±10).
- Unique strong match → `auto_strong` link (reversible, visible). Several possible matches → a review item. No match → continue.

**Step 4 — Single-transaction detectors (C3).**

| Rule code | Signal | Example | Produces |
|---|---|---|---|
| `INST_REF` | `(\d{1,2})\s*/\s*(\d{1,2})` near provider/instalment keywords | "ATOME INSTALMENT 1/3", "EPP 03/12", "ANSURAN 2/6" | bnpl_plan / card_instalment candidate with n, N = evidence; total principal / dates = **missing** |
| `PROVIDER_TOKEN` | explicit provider tokens: `SPAYLATER`, `SLOAN`, `ATOME`, `TIKTOK PAYLATER`, `GRAB PAYLATER`, `PTPTN`, `ASB-F`/`ASBF`, `HSG LN` | | kind proposal per token |
| `BILLER_CODE` | JomPAY biller codes / known biller names (TNB, Air Selangor, Indah Water, Maxis, CelcomDigi, Unifi, TIME, Astro) | "JOMPAY 5454 TNB" | recurring_bill candidate (moderate) |
| `KNOWN_SUB` | merchant in the known-subscription list (Netflix, Spotify, YouTube Premium, Apple.com/bill, Google One, Claude/Anthropic, iCloud, Disney+ Hotstar, Viu, Canva, ChatGPT…) | | subscription candidate (moderate after 1, strong after 2 matching cycles) |

**Step 5 — Recurrence detector (`RECUR_v1`).**
- Group by (merchant_key, account family, direction) over a 15-month window. Sort the dates and compute the gaps.
- Cadence fits when ≥ 80% of gaps fall in a band: weekly 6–8 days · fortnightly 13–16 · monthly 27–35 with stable day-of-month (σ ≤ 3) · quarterly 85–97 · annual 355–375.
- Minimum occurrences: weekly 4, fortnightly 3, monthly **3**, quarterly 2, annual 2 (or 1 + `KNOWN_SUB`).
- Amount profile: **fixed** if all amounts are within ±1%; **variable** if the coefficient of variation ≤ 0.5 and the merchant is a biller/utility; otherwise **irregular**.

**Step 6 — Classify (decision table, FR-COM-05).**

| Merchant type | Cadence | Amount | → proposal |
|---|---|---|---|
| known subscription | monthly/annual | fixed | subscription |
| biller / telco / utility | monthly | fixed or variable | recurring_bill |
| financing token / instalment ref | any | any | financing / bnpl / card_instalment |
| dining, coffee, groceries, transport, shopping categories | weekly/monthly | irregular or fixed | **spending habit** (never a commitment unless the user converts it) |
| generic marketplace (Shopee, Lazada, TikTok Shop) with no financing token | any | any | **no commitment proposal**. At most a "repeated shopping" habit; financing only with `PROVIDER_TOKEN` or document evidence |
| unknown merchant | monthly | fixed | subscription *or* bill → kind = `unknown`, review |

**Step 7 — Evidence quality.**
- **Strong:** instalment ref with N, or ≥ 3 fixed-amount monthly matches with a known subscription/biller.
- **Moderate:** cadence fits but the merchant type is unknown, or one known-subscription charge.
- **Weak:** 2 occurrences, or an irregular amount.
- Candidates **never** auto-confirm. Only *linking new occurrences to an already-confirmed commitment* may be automatic, and only on a unique strong match.

**Step 8 — Suppression and dedup.**
- The `fingerprint` is unique. Dismissed/ignored/habit/one-time fingerprints and `pattern_suppression` rows stop re-raising.
- A candidate that matches an existing commitment is shown as "looks like your existing X → Merge".

**Step 9 — Lifecycle monitors (each produces a review item; none mutates status silently).**

| Monitor | Trigger | Output |
|---|---|---|
| Price change | matched amount outside the version range | "Netflix went from RM55 to RM62 — update?" → new `commitment_version` on confirm |
| Billing date drift | 2 consecutive matches shifted by > window/2 | proposal to update `due_rule` |
| Missed charge | occurrence past its window with no link **and** statement coverage for that account and period is **complete** | `overdue` + "possibly cancelled?" prompt |
| Data gap | same as above but coverage incomplete (FR-DATA) | `data_gap`: **never** a cancellation (FR-COM-17) |
| Completion | link to occurrence n = N | proposal → `completed` |
| Unexpected extra charge | second charge in the same window | review: duplicate / extra / plan change |
| New financing | new `INST_REF` / `PROVIDER_TOKEN` not matching any plan | new candidate |

**Step 10 — AI assist (optional, AI on).**
- Used only for ambiguous merchant identity or financing relationship. Output is stored as `evidence_kind='ai_suggestion'`, weight ≤ 0.3. It can change a candidate's proposed kind or label, never its status.

## 5. Ledger treatment of commitment-related payments (no new templates needed)

| Flow | Postings (already defined in accounting-model §4) | Commitment link |
|---|---|---|
| Netflix RM55 on AMEX | `Dr 5490 Subscriptions 55 / Cr 2100-01 AMEX 55` (T01) | `charge` link to the Netflix occurrence; `card_cycle_id` = the cycle containing it |
| AMEX bill paid | `Dr 2100-01 / Cr 1100-01` (T05) | none to Netflix (it's the card's settlement) |
| Atome purchase RM300 | `Dr 5210 300 / Cr 2200-xx Atome 300` (Ph 4 template) | plan = commitment kind `bnpl_plan`, N = 3 |
| Atome 2/3 charged to AMEX | `Dr 2200-xx 100 / Cr 2100-01 100` (liability moves, no expense) | `payment` link to occurrence 2 |
| SLoan instalment from Maybank | `Dr 9200 [SLoan] / Cr 1100-01` → allocation to principal/interest (T14a/b) | `payment` link |
| PTPTN via payroll | payslip line → `Dr 2350 PTPTN` inside the salary breakdown journal | `payment` link (settlement_path `payroll_deduction`) |
| Subscription via TNG | `Dr 5490 / Cr 1200-01` | `charge`/`payment` link (same posting: TNG is cash) |

## 6. Cash-flow de-duplication rules (FR-COM-20..22, C8)

Every forecast line carries a **timing role**:
- `consumption`: spending recognised
- `liability_increase`
- `liability_settlement`
- `cash_out`

Each line also carries a **status**: `confirmed` / `estimated` / `candidate`.

| Rule | Statement |
|---|---|
| R1 | A `via_card` occurrence produces `consumption` + `liability_increase` on its date and **no `cash_out`**. Cash leaves only through that card's payable (actual or estimated) on the card due date. |
| R2 | If the occurrence's date falls inside a card cycle **with a verified/entered statement**, it's already inside `statement_balance`. The card payable is used as-is, and the occurrence isn't added again (dedup key: `card_cycle_id`). |
| R3 | If it falls in a cycle with **no statement yet**, the card's estimated payable for that cycle = known postings to date + expected `via_card` occurrences (each once) + scheduled instalments (BR-CC-09). Labelled Estimate. |
| R4 | `via_bnpl` → `liability_increase` on the BNPL account at purchase. Instalments are `liability_settlement` of BNPL, with `cash_out` only if paid from cash, or a move to the card liability if paid via card (then R1/R2 apply). |
| R5 | `payroll_deduction` reduces the **expected net salary** (FR-INC-17). No separate `cash_out`. |
| R6 | `direct_cash` / `via_ewallet` → `cash_out` (eWallet balance) on the due date. eWallet reloads are transfers and never count as cash out of the household. |
| R7 | Candidates are **excluded** from forecast totals by default and shown as "possible" in a separate band (FR-COM-25). |
| R8 | Monthly totals are reported separately: **monthly expenditure** (consumption) · **monthly debt service** (financing settlements, incl. card minimums) · **monthly bank cash outflow** (cash_out) · **subscriptions** · **contractual repayments**. Each total is computed once from its own role, never by adding the others. |

## 7. Phase split

| Phase | Commitments scope |
|---|---|
| **1** | `commitment`, `commitment_version`, `commitment_occurrence` (12-month horizon), `commitment_payment_link`. Manual create/edit/pause/cancel/complete. Manual link of a payment to an occurrence. "Upcoming payments" list (confirmed commitments only, no forecast maths). Kinds: subscription, recurring_bill, insurance, other_scheduled, plus a simple financing reference (label, financing account, expected instalment) without contract terms. |
| **2** | Evidence provenance columns become live (`statement_line_id`, `document_id`) |
| **3** | Discovery engine (§4), `commitment_candidate`, `commitment_evidence`, `detection_rule`, `pattern_suppression`, `spending_habit`, `merchant_alias`. Review UI. Auto-link to confirmed commitments. Lifecycle monitors. Habits report. |
| **4** | Contract schedules (`loan_contract`, `bnpl_plan`, EPP/IPP/BT/ABC) generate occurrences with `amount_basis='contract'`. Advanced reconciliation (early settlement, late fees, refunds, account/provider changes). |
| **5** | Forecast engine using §6 rules; scenario simulation |
