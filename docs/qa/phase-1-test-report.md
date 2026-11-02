# Finsight — Phase 1 Test Report (G2) and Automated UAT (G3)

| | |
|---|---|
| Report date | 2026-11-01 (rev 2; rev 1 was 2026-10-31) |
| Environment | macOS, Colima Docker, PostgreSQL 16, Python 3.14, Node / Next.js 15 |
| Reproduce | `make verify` (= `scripts/verify.sh`): every check below, output kept in `docs/qa/evidence/phase-1/` |
| CI | **None — not required** (owner decision 2026-11-01, SDLC v0.5). No remote CI has run, and none is claimed. |

## 0. Gate status

| Gate | Status | Recorded |
|---|---|---|
| **G2 Verification** | **CONDITIONALLY APPROVED** by the owner on 2026-11-01 (Option A) | Owner decision |
| ↳ Condition 1: formal code review, significant findings fixed | ✅ done (§5, `phase-1-code-review.md`) | evidence below |
| ↳ Condition 2: Hypothesis property tests for the financial invariants | ✅ done (§2) | `property-tests.txt` |
| ↳ Condition 3: AT-26/27 session expiry, AT-128 Secure cookie | ✅ done (§3) | `pytest-coverage.txt` |
| ↳ Condition 4: run the local checks and keep the evidence | ✅ done (`SUMMARY.txt`) | CI dropped by the owner |
| ↳ Condition 5: explain the RM500 net-worth difference | ✅ explained: the fixtures differ, not a defect (§4) | `test_uat_dataset_reconciles_to_s1` |
| ↳ **Waiver W-01** (money-module coverage target 95%) | ⏳ **temporary waiver approved**; now **94%**; must reach **≥ 95% before Phase 2 G2 exit** | `coverage-combined.txt` |
| **G3 UAT** | Automated browser UAT: PASSED (14/14). **Owner acceptance: ACCEPTED 2026-11-02** — the owner completed hands-on testing and accepted Phase 1 G3 (recorded at the owner's explicit instruction). | Owner |

## 1. Results summary (final `make verify`, see `evidence/phase-1/SUMMARY.txt`)

| Check | Result |
|---|---|
| Backend tests (pytest, real PostgreSQL) | **62 passed, 0 failed** (31 at rev 1) |
| Hypothesis property tests (2 suites × 500 examples in the evidence run) | **all pass** (§2) |
| Executable specification S1–S8 | pass. The design script's output is byte-identical to the approved `worked_examples.out.txt` |
| DB-enforced rules (balance, immutability, F1, 9200 reference, INV-09a liquid-line rule, role grants) | pass |
| Automated UAT (Playwright, real browser, isolated stack) | **14 / 14 passed**; `finsight check` afterwards: *All ledger invariants hold* |
| Web type check / production build | pass / pass (15 routes) |
| Lint (ruff) | clean |
| Security: bandit / pip-audit / pnpm audit | no high-severity bandit findings (the 2 low findings are the CLI's fixed-argument subprocess call) / no known vulnerabilities / none |
| Secrets & real-data scan (`scripts/check-secrets.sh`) | none found in the tracked files |

## 2. Property-based tests (owner condition 2)

`tests/test_properties.py` runs random event streams through the real services and PostgreSQL:
- spend, refund, transfer, top-up with fee, card repayment, shared purchase, payback, unknown money, classify (held / gift / earmarked gift / income), spend held money, earmark, release, salary (with or without payslip, matching or mismatching net), loan payment (split known or unknown), loan allocation, commitments, and **reversals of every one of these**.

Each example runs in its own transaction, which is rolled back afterwards. Each operation runs in a savepoint, and the
deferred balance trigger is forced to fire after every step. The ledger is then compared with an independent
in-memory model. That model also predicts which operations and reversals **must be refused**, and with which error
code. A refused operation must leave no trace.

| Property | Checked after every step |
|---|---|
| INV-01 | every journal balances (DB trigger forced) + `finsight check` |
| INV-03 | total expense = declared consumption only |
| INV-04 | card and loan balances = model |
| INV-06 | Δ net worth = income − expense − Δ suspense; each liquid account = model |
| INV-07 | payslip components = Σ gross; 4199 = net-only deposits + unexplained deposit-vs-net differences (AT-88) |
| INV-08 | no posted row ever changes or disappears |
| INV-09a | classification never moves a liquid balance |
| INV-09c | a reversed event's journals cancel exactly, per account |
| INV-10 | commitments never create postings |
| INV-11 | purchase gross = Σ portions |
| INV-12 | 9200 = unallocated payments; principal moves only by allocated principal |
| F1–F4 | spendable = free cash; held-for-others liability = model; unresolved = model; provisional flag and range = model |

Two suites:
- `test_random_event_streams_keep_every_invariant` — random interleavings.
- `test_lifecycles_with_reversals_keep_every_invariant` — realistic chains such as share → payback → undo, unknown money → classify → spend → undo, loan payment → split → undo, and salary → payslip → undo.

The evidence run used 500 examples each, with 0 failures. Hypothesis statistics in `property-tests.txt` show every
reversal path was exercised, including the refusals `has_settlements`, `loan_payment_allocated` and `fund_overdrawn`.

What the property tests caught while being written:
- **D-10:** commitment creation crashed when the card models hadn't been imported. The app was unaffected because it imports all models, but it is fixed.
- They also **confirmed CR-F1/F2/F3/F5/F6 were fixed**.
- One model mistake on my side, not a defect: deposit ≠ payslip net intentionally leaves the difference on 4199 (accounting-model T12, AT-88).

## 3. Session lifecycle and cookies (owner condition 3) — `tests/test_session_lifecycle.py`

| Test | Requirement | Result |
|---|---|---|
| Idle expiry: activity inside the window keeps the session; after `session_idle_min` + 1 min → 401 | AT-26 | ✅ |
| Absolute expiry: past `absolute_expiry` → 401 even while active; expiry = `session_absolute_hours` | AT-26 | ✅ |
| Logout revokes server-side: the replayed old cookie → 401, row `revoked_at` set | AT-27 | ✅ |
| Session ID rotated at every login | AT-128 | ✅ |
| Production defaults: `Secure` + `SameSite=Lax` + `Path=/` on both cookies; `HttpOnly` on the session only | AT-128 | ✅ |
| `FINSIGHT_COOKIE_SECURE=false` refused unless the base URL is localhost/127.0.0.1 | AT-128 | ✅ |

## 4. RM500 net-worth difference (owner condition 5) — fixtures differ; not an accounting defect

| | Approved worked example S1 (G1) | Automated UAT dataset |
|---|---|---|
| Father's RM3,000 | all RM3,000 held for Father | **S2/AT-152 branch:** RM2,500 held + **RM500 classified as a free gift** |
| Paid to the law firm | RM2,800 | **RM2,000** |
| Loan split | known at entry | unknown → 9200 → allocated 820/480 (same end state) |
| Cash & bank | 4,405.35 | 5,205.35 (+800 = 2,800 − 2,000) |
| Held for Father (liability) | 200 | 500 (+300) |
| Spendable | 4,205.35 | 4,705.35 |
| **Net worth** | **−259,654.65** | **−259,154.65** |

Δ net worth = +800 cash − 300 extra liability = **+RM500**. That is exactly the RM500 gift recognised as owned money
(income 4400). It is correct accounting for a different input.

The UAT deliberately combines S1 with the partial-classification scenario so the browser exercises both paths.
`test_uat_dataset_reconciles_to_s1` replays the UAT inputs through the services. It asserts every UAT-10 figure, the
4400 = −500 posting and the +500 bridge to S1. S1 itself still asserts −259,654.65 (`test_s1_baseline`).

## 5. Coverage (branch) — `coverage-combined.txt`

| Scope | Rev 1 | Now | Target (SDLC §7.2) | Status |
|---|---|---|---|---|
| Backend, tests + UAT combined | 88% | **89%** | ≥ 85% | ✅ |
| Money modules (ledger, transactions, funds, income, loans, cards, reports, commitments) | 93% | **94%** | ≥ 95% | ❌ **W-01 temporary waiver.** Must reach ≥ 95% before **Phase 2 G2 exit** |

## 6. Defects found and fixed in G2/G3

| ID | Sev | Found by | Defect | Fix / regression test |
|---|---|---|---|---|
| D-01 | **1** | UAT-14 | Login lockout never triggered per IP (`inet` vs string) | `test_lockout_counts_failures_per_real_ip` |
| D-02 | 2 | UAT-14 | First login after logout failed (stale CSRF) | UAT-13/14 |
| D-03 | **1** | UAT-02 | Setup form kept previous values (TNG got RM2,000) | UAT-02 |
| D-04 | 3 | UAT-02 | Hint/RM inside field labels (a11y) | UAT locators |
| D-05 | 2 | tests | Allocation unique-key collision (migration `0003`) | `test_card_cycle_edits_overrides_and_reports` |
| D-06 | **1** | tests | Reversed card payment's allocation still reduced "still to pay" | same |
| D-07 | 2 | tests | Commitment status not flushed | `test_commitment_cadences_variable_and_summary` |
| D-08 | 3 | tests | Reversing a missing journal said "unbalanced" | `test_post_journal_guards` |
| CR-F1..F19 | 2×Sev-1, 6×Sev-2, 11×Sev-3 | code review | see `phase-1-code-review.md` | `test_review_regressions.py` |
| D-09 | 2 | UAT (run on 1 Nov) | Payslip breakdown was dated at pay-period end, so a payslip entered before then was future-dated (EPF/PCB invisible, salary split across months) | Breakdown shares the provisional deposit's date; a stand-alone payslip is never later than today. `test_payslip_breakdown_is_never_future_dated` |
| D-10 | 3 | property tests | Commitment creation failed when card models weren't loaded | model registration; property suite |
| T-01 | test | UAT (run on 1 Nov) | UAT dated entries in the current month, so on the 1st some were in the future | UAT now uses the previous month |

**Open defects:** none at Sev-1 or Sev-2. Deferred Sev-3 items: CR-F12, CR-F16 (accepted) and CR-F17 (partial).

## 7. Traceability
Each test carries `@pytest.mark.req(...)` IDs (backend) or UAT IDs (UI). The Phase 1 requirement → test map is in
`docs/qa/phase-1-test-plan.md` §7. Review fixes are tagged `CR-Fn`, defects `D-nn`.

## 8. Not done (carried forward, not claimed)
- **W-01:** money-module coverage 94% → ≥ 95% (Phase 2 G2 exit criterion).
- Automated axe accessibility run; Schemathesis API fuzzing; mutation-testing baseline; mypy-strict / import-linter contracts (test plan §1).
- `routes.py` split into per-module routers (early Phase 2, owner-approved timing).
- Deferred review items CR-F12 and CR-F17 (Phase 2); CR-F16 accepted.
- **G3 owner acceptance:** the owner's own hands-on session (`make password` → `make up`, or `make api` + `make web`).
