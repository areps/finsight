# Phase 1 — Database Schema (PostgreSQL 16)

> **Revision 1.1 (G1 review):** event↔journal link table; event portions and reimbursement settlements (gross vs personal); append-only cash evidence status; loan accrued-charges leaf + 9200 sub-ledger reference; generic `reported_figure`; card payment allocation, cycle components and revisions; Phase 1 manual commitment tables. See §10 for the change log and migration strategy.

Conventions:
- PKs are `uuid` (v7, generated in the app).
- `created_at timestamptz default now()`.
- Money is `numeric(18,2)`.
- Business dates are `date` (MYT).
- Soft "archive" flags, never hard deletes, for anything the ledger references.
- Owning module shown in brackets.
- Tables marked *(designed, Phase N)* are specified now so Phase 1 keys and constraints won't need breaking changes. They are **not** created until their phase's migration.

## 1. Security [security]

```sql
auth_credential (            -- single row; FR-AUTH-02/03
  id               smallint primary key check (id = 1),
  password_hash    text not null,               -- Argon2id (m=64MiB,t=3,p=1 min)
  password_version integer not null default 1,  -- bump on change → invalidates sessions (FR-AUTH-04)
  updated_at       timestamptz not null
)

session (                    -- server-side sessions; FR-AUTH-05
  id_hash          bytea primary key,           -- SHA-256 of random 32-byte token; token only in cookie
  password_version integer not null,
  created_at       timestamptz not null,
  last_seen_at     timestamptz not null,
  absolute_expiry  timestamptz not null,
  user_agent       text, ip inet,
  revoked_at       timestamptz
)

login_attempt (              -- FR-AUTH-06 throttling
  id bigserial primary key, at timestamptz not null, ip inet, success boolean not null
)
-- index (ip, at), (at). Lockout = ≥ N failures in window (per IP and global).

audit_event (                -- security/admin events, not money
  id uuid pk, at timestamptz, kind text, detail jsonb   -- never contains password/token
)
```

## 2. Settings & onboarding [settings, onboarding, periods]

```sql
app_setting (key text primary key, value jsonb not null, updated_at timestamptz)
-- keys: reporting_period ('calendar'|'salary_cycle'), locale, ai_enabled(false), card_remaining_due_counts_credits(false)

onboarding_state (
  step text primary key,                 -- accounts | cards | salary | loans | bills | subscriptions | goals | import | review
  status text not null check (status in ('pending','done','skipped')),
  updated_at timestamptz
)
```

## 3. Institutions, counterparties, financial accounts [accounts]

```sql
institution (                -- seeded list, FR-ONB-04
  id uuid pk, code text unique, name text not null,
  kind text check (kind in ('bank','ewallet','bnpl','lender','employer','other')),
  is_islamic_capable boolean default false
)

counterparty (               -- people/merchants/employers referenced by earmarks, reimbursements
  id uuid pk, name text not null, kind text check (kind in ('person','merchant','employer','organisation')),
  archived boolean default false
)

financial_account (          -- a real-world account the user owns; FR-ACC-01
  id uuid pk,
  kind text not null check (kind in ('bank','cash','ewallet','credit_card','loan','bnpl','investment','retirement','property','other')),
  institution_id uuid references institution,
  nickname text not null,
  masked_number text check (masked_number ~ '^[*Xx•]*[0-9]{0,4}$'),   -- FR-ACC-05: last 4 only
  ledger_account_id uuid not null unique references ledger_account,   -- main leaf (cash / card / principal)
  accrued_account_id uuid unique references ledger_account,           -- loans only: accrued interest/profit due leaf (23x1-xx)
  is_liquid boolean not null,          -- derived from kind; drives fund-tag rule F1
  opened_on date, archived boolean default false
)

credit_card_profile (        -- 1:1 with financial_account where kind='credit_card'
  financial_account_id uuid pk references financial_account,
  credit_limit numeric(18,2),
  statement_day smallint check (statement_day between 1 and 31),
  due_day smallint check (due_day between 1 and 31),
  is_islamic boolean default false,
  remaining_due_counts_credits boolean     -- null = use app default (issuer profile, §5 accounting-model)
)
```

## 4. Ledger [ledger] — the core

```sql
ledger_account (
  id uuid pk,
  code text not null unique,                    -- '1100-01'
  name text not null,
  class text not null check (class in ('asset','liability','equity','income','expense','suspense')),
  parent_id uuid references ledger_account,
  is_leaf boolean not null,
  is_liquid boolean not null default false,     -- 1100/1150/1200 leaves
  is_system boolean not null default false,     -- seeded, not renamable code
  report_group text,                            -- e.g. 'spending', 'statutory', 'financing', 'employer_noncash'
  archived boolean default false
)

journal (
  id uuid pk,
  effective_date date not null,
  posted_at timestamptz not null default now(),
  kind text not null,                           -- template id: 'spend','transfer','ewallet_reload','card_repayment',
                                                --   'salary_net','salary_breakdown','unresolved_receipt','classify_unresolved',
                                                --   'fund_movement','opening_balance','reversal','reclassification','recon_adjustment', …
  memo text,
  reverses_journal_id uuid references journal,  -- T16
  corrects_journal_id uuid references journal,  -- T12 / reclassifications
  correction_group_id uuid,                     -- groups multi-journal corrections
  source text not null default 'manual' check (source in ('manual','import','system')),
  constraint one_correction_link check (not (reverses_journal_id is not null and corrects_journal_id is not null))
)
-- unique (reverses_journal_id) where reverses_journal_id is not null   -- a journal can be reversed once

fund (                       -- ADR-0003
  id uuid pk,
  kind text not null check (kind in ('owned_earmark','held_for_others','unresolved','reserved')),
  label text not null,                          -- "Legal fees (gift from Father)"
  counterparty_id uuid references counterparty,
  offset_account_id uuid references ledger_account,   -- 2400 leaf for held_for_others, 9100 for unresolved; null for owned/reserved
  status text not null default 'open' check (status in ('open','resolved')),
  created_at timestamptz, resolved_at timestamptz
)

posting (
  id uuid pk,
  journal_id uuid not null references journal,
  ledger_account_id uuid not null references ledger_account,
  amount numeric(18,2) not null check (amount <> 0),       -- debit +, credit −
  currency char(3) not null default 'MYR' check (currency = 'MYR'),   -- relaxed in Ph 2 with FX columns
  fund_id uuid references fund,                            -- only on liquid accounts or the fund's offset account (F1, trigger-checked)
  line_role text not null check (line_role in ('cash_movement','fund_movement','accrual','reclassification','opening')),
  category_tag text,                                       -- subcategory, e.g. 'grabfood'
  counterparty_id uuid references counterparty,
  ref_account_id uuid references financial_account,        -- sub-ledger reference, e.g. which loan a 9200 line belongs to
  event_id uuid,                                           -- the transaction_event that produced it (FK added after table creation)
  memo text
)

posting_evidence (           -- append-only; latest row per posting = current evidence status (INV-09b/c)
  id uuid pk, posting_id uuid not null references posting,
  status text not null check (status in ('unverified_manual','user_confirmed','statement_reconciled')),
  statement_line_id uuid,                                  -- Phase 2
  recorded_at timestamptz not null default now()
)
-- indexes: (ledger_account_id, journal_id), (fund_id) where fund_id is not null, (journal_id)
```

**Database-enforced rules (migration `0001_ledger_core`):**

| Rule | Mechanism |
|---|---|
| INV-01 balanced, ≥ 2 lines | `CONSTRAINT TRIGGER journal_balanced AFTER INSERT ON posting DEFERRABLE INITIALLY DEFERRED FOR EACH ROW` → at commit, `SUM(amount)=0 AND COUNT(*)>=2` for that journal, else `RAISE EXCEPTION` |
| INV-08 immutable | `BEFORE UPDATE OR DELETE ON journal / posting` → `RAISE EXCEPTION 'posted ledger rows are immutable'` (migrations run as owner role; the app role has no `TRUNCATE`) |
| Leaf-only postings | trigger: `ledger_account.is_leaf = true and archived = false` |
| F1 fund only on liquid or own offset | trigger: `fund_id is null or ledger_account.is_liquid or ledger_account.id = fund.offset_account_id` |
| F4 fund movement nets 0 per account | deferred trigger for `line_role='fund_movement'`: per (journal, account) Σ = 0 |
| 9200 lines carry a loan reference | trigger: account 9200 ⇒ `ref_account_id` is a loan/BNPL financial account |
| INV-09a | service rule + deferred trigger: journals of classification kinds contain no `cash_movement` postings |
| INV-09b | service rule: reversal refused if any reversed cash posting's latest evidence = `statement_reconciled` |
| App role least privilege | `finsight_app` role: SELECT/INSERT on ledger tables only; no UPDATE/DELETE grants |

F2/F3 (fund balance ≥ 0; held/unresolved cash vs offset) are validated in `ledger.service` before insert and covered by property tests. Phase 4 may add a deferred trigger once performance is measured.

**Derived views:**

```sql
v_account_balance(ledger_account_id, fund_id, as_of)        -- SUM(amount) by account, fund
v_fund_balance(fund_id, cash_balance, offset_balance)       -- for F2/F3 checks and "set aside" UI
v_journal_lines                                              -- journal + postings + account names (drill-down, INV-05)
```

## 5. User-level transactions [transactions]

```sql
transaction_event (          -- what happened in the real world, in plain terms
  id uuid pk,
  kind text not null,                       -- spend | shared_purchase | transfer | ewallet_reload | card_repayment |
                                            -- reimbursement_received | money_received_unknown | fund_spend | salary |
                                            -- loan_payment | bnpl_purchase | refund | opening_balance | …
  effective_date date not null,
  description text not null,
  gross_amount numeric(18,2) not null check (gross_amount > 0),   -- full merchant / transfer amount (RM60)
  merchant_counterparty_id uuid references counterparty,          -- "ZUS Coffee"
  payment_account_id uuid references financial_account,           -- original instrument (AMEX)
  payload jsonb not null,                   -- validated input, for audit and re-rendering only
  created_at timestamptz
)

event_journal_link (         -- one event ↔ many journals over time (CR-007)
  event_id uuid references transaction_event,
  journal_id uuid references journal,
  role text not null check (role in ('primary','correction','reversal','classification','allocation',
                                     'settlement','breakdown','reconciliation')),
  primary key (event_id, journal_id)
)
-- exactly one 'primary' per event (partial unique index); a journal may serve several events (e.g. one receipt settling two people's shares)

event_portion (              -- gross vs personal split of a purchase (CR-006, INV-11)
  id uuid pk, event_id uuid not null references transaction_event,
  portion text not null check (portion in ('personal','reimbursable','on_behalf','gift_funded')),
  counterparty_id uuid references counterparty,       -- whose share (reimbursable/on_behalf)
  category_code text,                                 -- expense category for personal portions
  amount numeric(18,2) not null check (amount > 0)
)
-- Σ portions per purchase event = gross_amount (deferred check)

reimbursement_settlement (   -- partial / multiple paybacks per person (FR-SHARE-03/05)
  id uuid pk, portion_id uuid not null references event_portion,
  posting_id uuid not null references posting,        -- the 1310 credit line of the receipt journal
  amount numeric(18,2) not null check (amount > 0),
  unique (portion_id, posting_id)
)
-- outstanding(portion) = amount − Σ settlements ≥ 0 (service check); one receipt may settle several portions
```

## 6. Income [income]

```sql
income_source (              -- FR-INC-01, FR-INC-20
  id uuid pk,
  name text not null,                       -- "Acme Sdn Bhd – salary"
  kind text not null check (kind in ('salary','bonus','commission','freelance','rental','dividend','other')),
  employer_counterparty_id uuid references counterparty,
  deposit_account_id uuid references financial_account,
  pay_frequency text check (pay_frequency in ('monthly','biweekly','irregular')),
  payday_rule jsonb,                        -- null = not configured (FR-PER-02: never invented)
  archived boolean default false
)

income_source_status (       -- effective-dated worker status / SKBBK participation (BR-SOC-03/04)
  id uuid pk, income_source_id uuid references income_source,
  effective_from date not null,
  worker_status text check (worker_status in ('local','foreign','unknown')),
  skbbk_participation text check (skbbk_participation in ('opted_in','opted_out','unknown','mandatory')),
  unique (income_source_id, effective_from)
)

income_record (              -- one per source per pay period — INV-07
  id uuid pk,
  income_source_id uuid not null references income_source,
  pay_period_start date not null, pay_period_end date not null,
  status text not null check (status in ('net_only','breakdown','payslip_verified')),   -- payslip_verified from Ph 2
  net_amount numeric(18,2) not null,
  gross_amount numeric(18,2),               -- null when net_only
  deposit_event_id uuid references transaction_event,   -- the bank deposit event (its cash line is never touched)
  current_breakdown_journal_id uuid references journal, -- latest breakdown/payslip journal; history via event_journal_link + correction_group_id
  revision integer not null default 1,                  -- payslip revisions for the same period (T19)
  unique (income_source_id, pay_period_start, pay_period_end)
)

income_line (                -- breakdown lines when known (manual in Ph 1, payslip in Ph 2)
  id uuid pk, income_record_id uuid references income_record,
  line_type text not null,                  -- basic, fixed_allowance, …, employee_epf, socso, skbbk, eis, pcb, zakat, advance_recovery, employer_epf, …
  side text not null check (side in ('earning','employee_deduction','employer_contribution','other')),
  amount numeric(18,2) not null check (amount >= 0)
)
```

## 7. Credit cards [cards] — separate balances (accounting-model §5)

```sql
card_cycle (                 -- one per card per statement; FR-CC-03 (manual in Ph 1 if CR-001 accepted)
  id uuid pk,
  card_account_id uuid not null references financial_account,
  statement_date date not null,
  due_date date not null,
  previous_balance numeric(18,2),
  statement_balance numeric(18,2) not null,
  minimum_due numeric(18,2) not null,       -- issuer's stated minimum (authoritative)
  source text not null check (source in ('manual','statement')),  -- 'statement' from Ph 2
  verified boolean not null default false,  -- true when confirmed from a statement
  unique (card_account_id, statement_date),
  check (due_date > statement_date), check (minimum_due <= statement_balance or statement_balance <= 0)
)
-- edits before verification allowed; once verified, corrections create card_cycle_revision rows (history kept)

card_cycle_revision (id uuid pk, card_cycle_id uuid references card_cycle, revised_at timestamptz,
  previous jsonb not null, reason text not null)

card_cycle_component (       -- optional statement breakdown (manual Ph 1, parsed Ph 2)
  id uuid pk, card_cycle_id uuid references card_cycle,
  component text not null check (component in ('purchases','cash_advances','cash_advance_fees','fees',
        'finance_charges','late_charges','instalments_billed','balance_transfers_in','payments','refunds',
        'reversals','adjustments_debit','adjustments_credit','rebates')),
  amount numeric(18,2) not null)

card_payment_allocation (    -- which statement a repayment pays (CR-001)
  id uuid pk, card_cycle_id uuid not null references card_cycle,
  posting_id uuid not null references posting,       -- the card-side Dr line of the repayment journal
  amount numeric(18,2) not null check (amount > 0),
  method text not null check (method in ('auto_oldest_open','user')),
  unique (card_cycle_id, posting_id)
)
-- Σ allocations per posting ≤ posting.amount; remainder = "credit towards next statement"

planned_payment (            -- user intent, NOT ledger
  id uuid pk,
  card_cycle_id uuid not null references card_cycle,
  from_account_id uuid references financial_account,
  amount numeric(18,2) not null check (amount > 0),
  planned_date date not null,
  status text not null default 'planned' check (status in ('planned','done','cancelled')),
  fulfilled_by_journal_id uuid references journal
)

v_card_cycle_status          -- derived per cycle:
  -- payments_allocated (Σ card_payment_allocation), credits_since_statement,
  -- remaining_due = greatest(0, statement_balance - payments_allocated [- credits if profile says so]),
  -- remaining_minimum_due = greatest(0, minimum_due - payments_allocated),
  -- ledger_current_outstanding = -SUM(postings on card account up to today),
  -- planned_total, planned_shortfall_vs_minimum, days_to_due
```

*(designed, Phase 4)*
```sql
card_minimum_estimate (card_account_id, cycle_period, estimated_minimum, components jsonb, rule_version, computed_at)
  -- never written into card_cycle; superseded when a verified cycle exists (BR-CC-08)
instalment_plan (...);
instalment_billing (plan_id, instalment_no, card_cycle_id, amount, unique(plan_id, instalment_no))  -- BR-CC-09
```

## 7a. Reported figures (cards, loans, EPF) [accounts]

```sql
reported_figure (            -- numbers stated by a bank/lender/EPF — never posted to the ledger
  id uuid pk, financial_account_id uuid references financial_account,   -- or ledger 1410 via system account
  kind text not null check (kind in ('current_outstanding','statement_balance','lender_outstanding',
        'settlement_quote','contractual_obligation','unbilled_charges','official_balance')),
  amount numeric(18,2) not null, as_of date not null,
  source text not null check (source in ('manual','statement','document')),
  document_id uuid,                                   -- Phase 2
  note text
)
```

## 7b. Commitments — Phase 1 manual subset [commitments] (full design: `docs/design/commitments.md`)

Phase 1 creates `commitment`, `commitment_version`, `commitment_occurrence` and `commitment_payment_link` exactly as specified in commitments.md §3.1. `origin_candidate_id` is left without an FK until Phase 3 creates `commitment_candidate`. The `commitments` module has **no ledger write access** (INV-10).

## 8. Designed now, created later (attachment points)

| Table | Phase | Attaches to |
|---|---|---|
| `document`, `statement`, `statement_line (posting_id unique)` | 2 | `posting` (1:1 match), `financial_account` |
| `payslip`, `payslip_line` | 2 | `income_record`, `income_line` |
| `rule_set`, `rule_row` (statutory, effective-dated) | 2 | — |
| `job` (worker queue) | 2 | `document` |
| `match_candidate`, `match_link` | 3 | `posting`, `journal` |
| `commitment_candidate`, `commitment_evidence`, `detection_rule`, `pattern_suppression`, `spending_habit`, `merchant_alias` | 3 | `commitment`, `posting`, `statement_line` |
| `loan_contract`, `islamic_financing_terms`, `bnpl_plan`, `instalment_*` | 4 | `financial_account`, `ledger_account` |

## 9. Migrations
- `0001_ledger_core`: ledger tables (incl. 9200, `posting_evidence`, `ref_account_id`), triggers, roles, chart-of-accounts seed.
- `0002_security`: auth, session, throttle, audit.
- `0003_accounts_events_income_cards`: institutions seed, financial accounts, events + links + portions + settlements, income, reported figures, card cycles/components/revisions/allocations, planned payments, views.
- `0004_commitments_manual`: commitment, version, occurrence, payment link.
- `0005_settings_onboarding`.
- Each has a downgrade, and CI runs upgrade → downgrade → upgrade on an empty DB and on a seeded fixture DB.

## 10. Revision 1.1 change log & migration strategy

| Change (review item) | Why |
|---|---|
| `transaction_event.journal_id` → `event_journal_link` (D, CR-007) | one real-world event gains journals over time (classification, allocation, correction, settlement); journals can serve several events |
| `gross_amount`, `merchant_counterparty_id`, `payment_account_id`, `event_portion` (B6, CR-006) | gross merchant RM60 vs personal RM12 |
| `reimbursement_settlement` (D) | multiple people, partial settlements |
| `posting_evidence` (B5, CR-008) | precise INV-09b/c; postings themselves stay immutable |
| `financial_account.accrued_account_id`, `posting.ref_account_id`, ledger 9200 (B3, CR-003) | unknown loan split; accrued profit/interest |
| `reported_figure` replaces `card_cycle.issuer_current_outstanding*` (B3, CR-001) | one place for bank/lender/EPF-stated figures |
| `card_payment_allocation`, `card_cycle_component`, `card_cycle_revision` (CR-001) | payment allocation, components, history |
| Phase 1 commitment tables (C, CR-005) | manual commitments; future discovery attaches without redesign |
| `income_record.deposit_event_id`, `current_breakdown_journal_id`, `revision` (B4) | payslip revisions without duplicating income |

**Migration strategy.**
- Nothing is implemented yet, so all of the above go into the **initial** migrations. Ordering: `0001_ledger_core` (+9200, `posting_evidence`, `ref_account_id`), `0002_security`, `0003_accounts_events_income_cards` (+`event_*`, `reimbursement_settlement`, `reported_figure`, card tables), `0004_commitments_manual`, `0005_settings_onboarding`.
- **From Phase 2 onward: additive-only ("expand → migrate → contract")**:
  - New tables and nullable columns first; backfill by idempotent scripts; constraints tightened only after backfill is verified.
  - Ledger tables (`journal`, `posting`) are never altered destructively. New meaning is added via side tables (`posting_evidence`, links).
  - Each migration has a downgrade and is tested upgrade→downgrade→upgrade on an empty DB and on a fixture DB, with `finsight check` invariants run after.

## 11. Phase-readiness review (D)

| Question | Answer |
|---|---|
| Reimbursements: multiple people, partial settlement? | yes: `event_portion` per person + `reimbursement_settlement` many-to-many |
| Partial fund reclassification? | yes: classification amount ≤ unresolved balance (S2) |
| Gross vs personal spending? | yes: event gross + portions (INV-11) |
| Bank deposit duplicated by payslip? | no: breakdown is non-cash, linked to the deposit event (INV-07/09a) |
| Loan payment awaiting allocation? | yes: 9200 + `ref_account_id` (INV-12) |
| Card payments follow statement-cycle timing? | yes: `card_payment_allocation` (oldest open cycle) |
| Commitments attach to existing accounts? | yes: `funding_account_id`, `financing_account_id` |
| Discovery without changing double-entry assumptions? | yes: commitments are metadata linking to postings (INV-10) |
| Event↔journal flexible for corrections / evidence / linked events? | yes: `event_journal_link` roles + `posting_evidence` + Phase 2 `statement_line.posting_id` |
