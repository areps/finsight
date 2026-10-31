# Phase 1 — Test Plan

| | |
|---|---|
| Version | 1.2 — CI removed; local verification evidence (SDLC v0.5). 1.1: G1 review revision |
| Scope | SRS v0.5 Phase 1 requirements (see design README §2) |
| Exit gate | SDLC G2 (all items below green), then G3 UAT |

## 1. Test levels & tools

| Level | Tool | Phase 1 focus | Gate |
|---|---|---|---|
| Static | ruff, mypy `--strict` on `ledger/`, `transactions/rules.py`, `reports/rules.py`, `funds/`; ESLint, `tsc --strict`; import-linter contracts (module boundaries, ADR-0001) | All code | Gate blocker |
| Unit | pytest, Vitest | Posting templates T01–T17, report rules, card derivations, period resolution, money formatting | Gate blocker |
| Property-based | Hypothesis | Random event streams over a seeded chart: INV-01, 03, 04, 06, 07, 08, 09, INV-F (F1–F5) | Gate blocker |
| Scenario (acceptance) | pytest + YAML scenario files `tests/scenarios/AT-xx.yaml` (given accounts/events → expected balances, report figures, journal lines) | AT list in §2 | Gate blocker |
| Integration (DB) | pytest + Testcontainers Postgres 16 | Triggers (balance, immutability, leaf-only, fund-on-liquid, fund-movement nets 0), unique constraints, app-role grants, migrations up/down/up | Gate blocker |
| API contract | Schemathesis against OpenAPI; pytest httpx | Every endpoint: auth required, CSRF on writes, problem+json errors, money as strings | Gate blocker |
| E2E | Playwright (desktop + 390 px mobile, light + dark) | Login → setup → add transactions → dashboard figures; lockout; logout | Gate blocker (run locally via `scripts/uat.sh`) |
| Accessibility | axe-core in Playwright | Core screens | Serious/critical = blocker |
| Security baseline | gitleaks, pip-audit, npm audit, bandit + AT-79/80/81/125–128 | — | Gate blocker |
| Mutation | mutmut on `ledger/`, `transactions/rules.py`, `reports/rules.py` | Report score (target ≥ 80% from Ph 4; Ph 1 is a baseline) | Informational |

Coverage floors (SDLC §7.2): money-logic packages ≥ 95% branch; backend ≥ 85% line; web logic ≥ 70% line.

## 2. Acceptance scenarios in Phase 1 scope

| AT | Scenario | Key assertions | Reqs |
|---|---|---|---|
| **AT-01** | Card → TNG RM200 reload, then RM8 TNG parking | TNG balance 192; AMEX owed 200; **spending = 8** (reload contributes 0) | FR-CC-01, FR-TXN-06 |
| **AT-02** | Bank → card repayment RM200 | Bank −200; AMEX owed −200; spending unchanged | FR-CC-02, FR-LED-08 |
| AT-03 (manual) | Father RM3,000 received unknown → classified *holding for others* → RM3,000 paid to law firm | Personal spending 0; personal income 0; bank net 0; 2400 = 0; fund resolved | FR-PASS-04 (manual path) |
| **AT-04 / AT-107** (manual) | RM3,000 → RM2,800 paid → RM200 remains | RM200 excluded from spendable; shown under its bucket; resolve via return / release / reclassify | FR-PASS-03/07 |
| **AT-05** (manual split) | ZUS RM60 on card, my share 12, others 48 | Spending 12; receivables 48; AMEX owed 60 | FR-SHARE-02 |
| AT-07 / AT-08 (manual) | Reimbursements received in parts | Receivables reduce; income unchanged | FR-SHARE-04 |
| **AT-124** | Third-party vs owned earmark vs unresolved | Spendable excludes all three; net worth: held excluded, owned included, unresolved → provisional | FR-PASS-08 |
| **AT-130** | Unresolved RM3,000 | Bank includes 3,000; no liability created; 9100 = −3,000; net worth provisional with range; after classification → not provisional, **bank line unchanged** (same posting IDs, same balance) | AQ-06, INV-09a |
| **AT-89** | Month with manual net-only income | 4199 credited; dashboard "net, unverified" | FR-INC-02 |
| **AT-129** (manual breakdown) | Net-only salary posted, then breakdown added | Correction journal has **0 cash lines**; bank balance identical; income = gross once; EPF in 1410; PCB in 5850 (not an asset) | AQ-01/02, INV-07/09 |
| AT-88 (manual) | Deposit 4,300 vs net 4,295.35 | RM4.65 stays on 4199, flagged; nothing plugged | AQ-02 |
| **AT-111** | EPF tracking off | Employee EPF in 1410 labelled unverified; excluded from cash/spendable; shown separately under net worth | AQ-01, BR-EPF-03/05 |
| **AT-112** | PCB posted | 5850 expense; net worth not increased by PCB; no 1330 entry without assessment | BR-TAX-01a |
| AT-85 (manual) | Employer EPF entered in breakdown, tracking off | Memo only; no posting; not in income/cash | BR-PAY-01 |
| **AT-105** | Switch calendar ↔ salary cycle | Report periods change; ledger row count and hashes unchanged | FR-PER-01/04 |
| **AT-106** | No payday set | Salary-cycle option disabled; API 409 `payday_not_configured` | FR-PER-02 |
| **AT-109** | Fresh install, one account | Dashboard renders; completeness prompts; checklist shown | FR-ONB-01/03/05/06 |
| **AT-79** | Every route and file without a session | 401 (API) / redirect to login (web); `/health` is the only exception and returns no data | FR-AUTH-01 |
| **AT-80** | `finsight set-password` | Old sessions rejected; new password works; audit event written (no secret) | FR-AUTH-03/04 |
| **AT-81** | No credential configured | API refuses to start with a clear message | FR-AUTH-03 |
| **AT-125** | POST without / with wrong CSRF token or foreign Origin | 403 `csrf_failed`; nothing written | FR-AUTH-11 |
| **AT-126** | 6th failed login in window | 429 `locked_out` with `retry_after`; correct password also refused during lockout | FR-AUTH-06 |
| **AT-127** | (Phase 1 form) private resources fetched without session / with guessed UUID | 401/404; `Cache-Control: no-store` | NFR-SEC-07 |
| **AT-128** | Session cookie attributes | `Secure`, `HttpOnly`, `SameSite=Lax`, rotated on login; `Secure=false` only with localhost base URL | FR-AUTH-05 |
| AT-26 / AT-27 | Session expiry (idle, absolute), logout | Expired → 401; logout revokes server-side | FR-AUTH-05 |
| P1-01 | Duplicate salary period | 409 `period_duplicate`; no journal written | INV-07 |
| P1-02 | Reverse a transaction | Mirror journal; original visible and marked; reversing twice → 409 | FR-LED-05 |
| P1-03 | Attempt UPDATE/DELETE on posting via app role and owner role | Both rejected by trigger / grants | INV-08 |
| P1-04 | Unbalanced journal injected below the service layer | Commit fails at deferred trigger | INV-01 |
| P1-05 | Fund tag on a non-liquid account; fund overdraw | Rejected (`fund_overdrawn`, trigger error) | F1, F2 |
| P1-06 | Transfer earmarked money Maybank → TNG | Fund tag preserved; spendable unchanged | F5 |
| P1-07 | Idempotency-Key replay of POST /transactions | Single journal; identical response | API §1 |
| P1-08 | Money JSON | All money fields are strings; floats rejected on input (`validation_failed`) | ADR-0002 |
| P1-09 *(CR-001 approved)* | Card cycle: statement 1,000 / minimum 50; pay 30 then 40 | remaining_minimum: 20 → 0; remaining_due: 970 → 930; ledger outstanding independent; planned payments not in ledger | FR-CC-13 (design) |
| P1-10 *(CR-001 approved)* | Issuer outstanding differs from ledger | Gap shown; no adjustment journal created | AQ-04 |

### 2a. Added by the G1 review (Phase 1 scope)

| AT | Scenario | Key assertions | Reqs |
|---|---|---|---|
| **AT-149** | RM1,300 housing payment, split unknown | cash −1,300 once; 9200 +1,300; verified principal 265,000; provisional remaining balance 263,700–265,000; 9200 not in assets/spendable; NW provisional [NW, NW+1,300] (S3a) | FR-LOAN-16, INV-12 |
| **AT-150** | Allocation 820/480 later; then accrual 475 + allocation 475/825 | principal 264,180 → 263,355; accrued due cleared; **0 cash lines**; 9200 = 0 (S3b/c) | FR-LOAN-17 |
| **AT-151** | ZUS gross RM60, my share 12; Ben pays 18, Chong pays 10 | gross merchant 60; personal 12; reimbursable 48; reimbursed 28; outstanding 20 (Aina 12, Chong 8) | FR-SPEND-10, FR-SHARE-08, INV-11 |
| **AT-152** | 3,000 unresolved → 2,500 held → 500 free gift | Maybank stays 4,000 at every step; F3 holds; NW range 1,000–4,000 → 1,000–1,500 → 1,500 final (S2) | FR-PASS-09/11 |
| **AT-153** | Three payslips (tracking off) then official EPF 30,000 | 1410 1,650 → 30,000 via employer 1,950 + pre-Finsight 26,400, each evidenced; contributions not re-posted; take-home 12,486.05; 4700 excluded from income (S4). **Variant S4b:** official balance with no explanation → nothing posted, difference shown, EPF unverified | FR-INC-21 |
| **AT-154** | Reverse a mistaken manual RM50 spend; attempt to reverse a statement-reconciled RM70; recategorise the RM70 | reversal allowed (balance restored, audited); plain reversal of reconciled cash refused; controlled correction (reversal + corrected replacement in one group, balance re-reconciles) allowed (S5b); recategorise keeps cash | INV-09a/b/c |
| **AT-157** | Transfer Maybank → CIMB RM500 | no spending; consolidated cash in/out excludes it | FR-CF-03 |
| **AT-165** | Cycles Sep (800 / min 40) and Oct (1,260 / min 63); repayments 1,000 then 1,300 | 1,000 → Sep 800 + Oct 200; 1,300 → Oct 1,060 + 240 credit towards next statement; remaining minimums 0; user override recorded (S8) | FR-CC-16 |
| **AT-166** | Law firm paid from unresolved money before classifying → held vs gift | held: spending 0, 2400 = 200; gift: spending 2,800, 200 earmarked; bank unchanged by classification (S2X) | FR-PASS-10 |
| **AT-167** | Revised payslip for October | old breakdown reversed (non-cash), new posted, same correction group; income counted once | FR-INC-23, INV-07 |
| **AT-168** | Payslip with RM200 advance recovery | employer advance −200; spending unchanged; net 4,095.35 | FR-INC-22 |
| **AT-145 / AT-146** (manual) | Link two payments to one commitment occurrence; link a partial payment | paid vs partially_paid with outstanding | FR-COM-03 |
| **AT-169** | Create/confirm/edit/cancel commitments | zero journals/postings created | INV-10 |

Phase 3–5 tests from the review (AT-137..144, 147, 148, 155, 156, 158..164) are catalogued in SRS §4 and will be planned in those phases' test plans.

### 2b. Executable specification
`docs/design/phase-1/verification/worked_examples.py` (scenarios S1–S6) is the agreed numerical specification. In Phase 1 it gets ported into `tests/scenarios/` YAML: same inputs, same expected outputs, run against the real API and DB. Any divergence is a Sev-1 defect.

## 3. Property tests (Hypothesis)

The generator produces random valid sequences of Phase 1 events (spend, refund, transfer, reload, repayment, shared purchase, reimbursement, unknown money → classify, fund spend/release/return, salary net-only → breakdown, loan repayment, reversals) over 2–6 accounts.

| Property | Statement |
|---|---|
| INV-01 | Every stored journal sums to 0 with ≥ 2 lines |
| INV-03 | Σ expense postings = Σ declared consumption amounts in the generated events (reloads, transfers, repayments, reimbursements, loan principal contribute 0) |
| INV-04 | Card/loan liability = Σ charges − Σ repayments per account (no double-recorded liabilities) |
| INV-06 | Δ(cash & bank) = Σ cash_movement on liquid accounts; Δ net worth = income − expense − Δ(9100) |
| INV-07 | For each (source, period), salary income counted once regardless of net-only → breakdown order |
| INV-08 | Row counts of `posting` never decrease; no row hash changes |
| INV-09a | For every classification-only journal, every liquid account balance before = after and no cash_movement line exists |
| INV-09b | No reversal ever targets a statement-reconciled cash posting (Ph 1: user_confirmed requires confirmation flag) |
| INV-09c | Reversals of unverified manual cash entries mirror all lines exactly once |
| INV-10 | Random commitment operations interleaved with events: posting count depends only on events |
| INV-11 | For every purchase event: gross = Σ portions = |instrument line| |
| INV-12 | Loan principal changes only by allocated principal amounts; 9200 per loan = Σ unallocated payments |
| INV-F | F1–F5 hold after every step; spendable = Σ free-fund liquid balances |

## 4. Test data
- Synthetic seeded profiles in `tests/fixtures/profiles/` (including the S1–S6 scenario data). Example `typical_month.yaml`: Maybank Savings, CIMB, TNG, Maybank AMEX, UOB card, Acme salary (net 4,295.35), ZUS split, father's RM3,000.
- No real statements, payslips or account numbers anywhere in the repo (gitleaks plus a custom fixture linter for 12+ digit runs).

## 5. Phase 1 test report (G2 deliverable)
`docs/qa/phase-1-test-report.md` will contain:
- actual command output from the local verification suite (`make verify`), retained in `docs/qa/evidence/phase-1/` (no CI — SDLC v0.5)
- the traceability matrix (requirement → tests → status), generated by `scripts/traceability.py`
- coverage numbers, property-test example counts, mutation baseline
- security scan results
- open defects by severity, and waivers (if any) with reasons

## 6. UAT (G3) outline
`docs/qa/phase-1-uat.md` will hold a script for you to run on the local stack:
1. Set the password on the server and log in.
2. Get locked out deliberately, then wait it out.
3. Run guided setup with your real account list (balances optional).
4. Record a TNG reload from your card, a parking spend, a card repayment and a ZUS split.
5. Record an "unknown" receipt and classify it.
6. Enter a salary (net-only), then add its breakdown.
7. Switch reporting period.
8. Check every dashboard tile's explanation.

You sign off pass/fail per step.

## 7. Phase 1 requirement → test traceability (seed for `docs/qa/traceability.md`)

| Requirement group | Tests |
|---|---|
| FR-AUTH-01..07/11, NFR-SEC-07/08 | AT-79, 80, 81, 125, 126, 127, 128, 26, 27 |
| FR-LED-01..08 | AT-01, 02, P1-02, P1-03, P1-04, INV-01/08 |
| FR-LED-10/11/12 | AT-150, 153, 154, 167; P1-10 |
| FR-TXN-01/02/06, FR-CC-01/02 | AT-01, 02, 157 |
| FR-CC-15/16/17 (CR-001) | AT-165, P1-09, P1-10 |
| FR-PASS-01..11 (CR-002, CR-008) | AT-03, 04, 107, 124, 130, 152, 166, P1-05, P1-06 |
| FR-SHARE-01..05/08 (CR-002, CR-006) | AT-05, 07, 08, 151 |
| FR-SPEND-10 (capture) | AT-151, INV-11 |
| FR-LOAN-16/17/18 (CR-003) | AT-149, 150, INV-12 |
| FR-INC-01/02/20..23, AQ-01/02 | AT-85, 88, 89, 111, 112, 129, 153, 167, 168, P1-01, INV-07 |
| FR-COM-01/03/04/23/24 (CR-005) | AT-145, 146, 169, INV-10 |
| FR-PER-01/02/04 | AT-105, 106 |
| FR-ONB-01/03/04/05/06 | AT-109 |
| FR-BRAND-01..04, FR-UI-01..03 | E2E visual checks, axe |
| API conventions | P1-07, P1-08, Schemathesis |
