# Finsight — Phase 1 Test Report (G2) and Automated UAT (G3)

| | |
|---|---|
| Date | 2026-10-31 |
| Build | branch `main` (commits after `63be17c`) |
| Environment | macOS, Colima Docker, PostgreSQL 16, Python 3.14, Node 26 / Next.js 15 |
| How to reproduce | `make test` (backend + type check) · `scripts/uat.sh` (UAT, HTML report in `docs/qa/uat-report/`) · `UAT_COVERAGE=1 scripts/uat.sh` |

## 1. Results summary

| Gate item | Result |
|---|---|
| Backend tests (pytest, real PostgreSQL) | **31 passed, 0 failed** |
| Executable specification S1–S8 (approved worked examples) | **all pass** (same figures as `docs/design/phase-1/verification`) |
| DB-enforced rules (balance, immutability, F1, 9200 ref, role grants) | pass (`test_db_enforces_ledger_rules`, `test_post_journal_guards`) |
| Automated UAT (Playwright, real browser, isolated stack) | **14 / 14 passed** (§3) |
| Ledger invariant audit after UAT (`finsight check`) | **All ledger invariants hold** |
| Web type check (`tsc --strict`) / production build | pass / pass (15 routes) |
| Lint (ruff) | clean |
| Security: bandit | 0 high, 0 medium, 2 low (fixed-argument `alembic` subprocess in the CLI — accepted) |
| Security: pip-audit / pnpm audit | no known vulnerabilities (PostCSS pinned ≥ 8.5.23 via override) |
| Accessibility | labels fixed so every field's accessible name is its label (found by UAT); formal axe run not yet automated |

## 2. Coverage (branch)

| Scope | Result | Target (SDLC §7.2) | Status |
|---|---|---|---|
| Backend, unit/scenario tests only | 85% | — | — |
| Backend, tests + UAT combined | **88%** | ≥ 85% | ✅ |
| Money modules (ledger, transactions, funds, income, loans, cards, reports, commitments) | **93%** | ≥ 95% | ❌ short by 2 points |
| Web logic | not measured (UI only; no money arithmetic in the web app) | ≥ 70% | n/a |

**Waiver request (W-01):** the remaining 7% of money-module branches are mostly defensive error messages
(e.g. "person not found" after a valid lookup). Proposal: accept 93% for G2 and raise to ≥ 95% during Phase 2
alongside the import tests, which exercise the same services.

## 3. Automated UAT (G3) — Playwright, drives the real UI

| ID | Step | Result |
|---|---|---|
| UAT-01 | Password gate: protected pages redirect; API returns 401; correct password signs in | ✅ |
| UAT-02 | Guided setup: Maybank RM2,000, TNG, AMEX owing RM1,000 (limit, statement/due days), salary source, first salary RM4,295.35 → Cash & bank **RM6,295.35** | ✅ |
| UAT-03 | TNG top-up RM200 from AMEX shows "Your spending: RM0.00"; RM8 parking is spending | ✅ |
| UAT-04 | ZUS RM60 split (my RM12; Aina/Ben/Chong); Ben pays back RM18 → still owed **RM30** | ✅ |
| UAT-05 | Card payment RM1,000; statement RM1,260 / min RM63 → owed now **RM260**, still to pay **RM260**, minimum left **RM0** | ✅ |
| UAT-06 | Father's RM3,000 unknown → net worth PROVISIONAL → RM2,500 held for Father, RM2,000 paid to law firm on his behalf, RM500 classified as a free gift | ✅ |
| UAT-07 | Payslip breakdown added later: bank balance unchanged; EPF **RM550** recorded as retirement | ✅ |
| UAT-08 | Housing loan RM265,000; RM1,300 payment without split → "waiting for split", verified principal unchanged; breakdown 820/480 → **RM264,180** | ✅ |
| UAT-09 | Netflix RM55 commitment on AMEX: shown "on card — paid via card bill"; no transaction created | ✅ |
| UAT-10 | Dashboard: Cash & bank **RM5,205.35**, Spendable **RM4,705.35**, Cards **RM260**, Net worth **−RM259,154.65** (not provisional); spending RM20; gross at shops RM2,068; gross salary RM5,000 | ✅ |
| UAT-11 | Switch to salary cycle (payday 25) and back: periods change, ledger identical | ✅ |
| UAT-12 | Mistaken RM50 entry reversed with reason: history kept, spendable restored | ✅ |
| UAT-13 | Logout ends the session (API 401) | ✅ |
| UAT-14 | 5 wrong passwords → 6th attempt (even correct) locked | ✅ |

## 4. Defects found and fixed during G2/G3

| ID | Sev | Found by | Defect | Fix | Regression test |
|---|---|---|---|---|---|
| D-01 | **1** (security) | UAT-14 | Login lockout never triggered per IP: Postgres returns `inet` as `IPv4Address`, compared to a string | compare as strings | `test_lockout_counts_failures_per_real_ip` |
| D-02 | 2 | UAT-14 | First login after logout failed (CSRF token bound to the old session) | logout issues a fresh pre-login token; client refreshes a stale token once | UAT-13/14 |
| D-03 | **1** (money) | UAT-02 | Setup's account form kept previous values → TNG silently got Maybank's RM2,000 opening balance | form resets after each add | UAT-02 asserts TNG RM0.00 |
| D-04 | 3 | UAT-02 | Hint text and "RM" were part of field labels (accessibility) | hints moved outside labels; RM `aria-hidden` | UAT locators by accessible name |
| D-05 | 2 | test_flows_more | User card-payment allocation + automatic allocation for the same statement collided (unique key) | unique key includes method (migration `0003`) | `test_card_cycle_edits_overrides_and_reports` |
| D-06 | **1** (money) | test_flows_more | A reversed card payment's manual allocation still reduced "still to pay" | allocations of reversed payments are removed | same |
| D-07 | 2 | test_flows_more | Commitment "payments made" read stale status (no autoflush) | flush after status change | `test_commitment_cadences_variable_and_summary` |
| D-08 | 3 | test_guards | Reversing a non-existent entry said "unbalanced" instead of "not found" | existence checked first | `test_post_journal_guards` |

Open defects: **none**.

## 5. Traceability
Each test carries `@pytest.mark.req(...)` IDs (backend) or UAT IDs (UI); the Phase 1 requirement → test map is in
`docs/qa/phase-1-test-plan.md` §7. All Phase 1 *Must* groups have at least one passing test.

## 6. Not yet done (carried forward)
- Hypothesis property tests over random event streams (INV-03/04/06/07/09 are proven by scenarios S1–S8 and UAT, not yet by randomised streams).
- Automated axe accessibility run; Schemathesis API fuzzing; mutation baseline.
- CI workflow is committed (`.github/workflows/ci.yml`) but has not run (no remote repository yet).
