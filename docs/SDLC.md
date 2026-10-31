# Finsight — SDLC & Quality Assurance Plan

| | |
|---|---|
| Version | 0.5 — owner decision 2026-11-01: **no CI/CD** (no GitHub Actions, remote runners, deployment pipelines or CI-green gate); mandatory **local automated verification** (`make verify`) with retained evidence instead. 0.4: personal-only scope; lightweight security baseline; **deployment is not part of this lifecycle** |
| Model | Iterative-incremental (phased), V-model verification per phase |
| Roles | **Product owner / approver / UAT:** user · **Dev + QA:** Claude Code |

Why this model: requirements are well understood up front (SRS) but large; accounting correctness needs each layer verified before the next builds on it. Each phase is a mini-waterfall with its own design → build → verify → UAT → release, gated by user go/no-go.

---

## 1. Lifecycle stages & gates

```
Requirements ─▶ Design ─▶ Build ─▶ Verify ─▶ UAT ─▶ Release ─▶ Maintain
     G0            G1        (PRs)     G2       G3       G4
```

| Gate | Entry criteria | Exit criteria (all required) | Approver |
|---|---|---|---|
| **G0 Requirements** | Sources collected | `SRS.md` + domain reference reviewed; no blocking open issues; accounting questions (SRS §7.3) decided or defaults accepted; SRS version signed off | User |
| **G1 Design** (per phase) | G0 passed | Phase design doc: architecture/ADR, data model changes, API contracts, accounting journal rules, test plan listing AT/INV IDs covered; **every statutory/provider value the phase encodes is verified against its official source (OI-14) or explicitly flagged estimate-only** | User |
| **G2 Verification** (per phase) | Phase features built | Local verification suite (`make verify`) passes and its output is retained under `docs/qa/evidence/phase-N/`; all phase AT-xx pass; invariants pass; coverage thresholds met; no open Sev-1/Sev-2 defects; security scans clean or waived with reason; code review done | Claude (evidence) |
| **G3 UAT** (per phase) | G2 passed | User walks through UAT script on running app; signs UAT record; defects logged | User |
| **G4 Release** | G3 passed | Version tagged, CHANGELOG updated, migrations tested (upgrade + downgrade), release notes incl. data-migration/upgrade notes. No deployment checklist or sign-off. | User |

**No phase starts until previous phase passes G3.** No code before G1 approval of that phase.

---

## 2. Artefacts (all in repo, versioned)

| Artefact | Location | When |
|---|---|---|
| Source requirements | `docs/requirements/` | Frozen inputs |
| SRS (numbered reqs) | `docs/SRS.md` | G0, updated via change control |
| SDLC/QA plan | `docs/SDLC.md` | G0 |
| Architecture + ADRs | `docs/architecture.md`, `docs/adr/NNNN-*.md` | G1 |
| Accounting rules (journal templates per scenario) | `docs/accounting-model.md` | G1 Ph1, extended each phase |
| Test plan per phase | `docs/qa/phase-N-test-plan.md` | G1 |
| Traceability matrix | `docs/qa/traceability.md` (generated) | G2 |
| Test report per phase | `docs/qa/phase-N-test-report.md` | G2 |
| UAT script + record | `docs/qa/phase-N-uat.md` | G3 |
| CHANGELOG | `CHANGELOG.md` | G4 |
| Defect log | GitHub Issues (or `docs/qa/defects.md` if no remote) | ongoing |

---

## 3. Requirements management & change control

- Requirement IDs (`FR-*`, `NFR-*`, `AT-*`, `INV-*`) are **stable**; never reused.
- Change request = edit SRS in a PR titled `CR: <summary>`, with impact (phases, tests affected). User approves before implementation.
- SRS version bumps: minor for additions/clarifications, major for scope changes.
- Anything Claude infers that isn't in sources is tagged `A` and needs user acceptance.

## 4. Traceability

- Every test carries requirement IDs: pytest `@pytest.mark.req("FR-CC-01","AT-01")`; Vitest/Playwright via title tag `[FR-CC-01]`.
- Every PR description lists requirement IDs touched.
- Script `scripts/traceability.py` builds `docs/qa/traceability.md`: Requirement → tests → status. **G2 fails if any in-phase `M` requirement has zero passing tests.**

---

## 5. Configuration management

- **Git** from day one. Branches: `main` (always releasable) + short-lived `feat/…`, `fix/…`, `docs/…`.
- Every change via PR to `main` (even solo), squash merge.
- Conventional Commits (`feat(ledger): …`), referencing req IDs.
- Semantic versioning; tag per phase release (`v0.1.0` = Phase 1).
- DB changes only via Alembic migrations; each migration has downgrade + test.
- Secrets never committed: `.env` git-ignored, `.env.example` committed, gitleaks pre-commit + `make verify`.
- Dependencies pinned (lockfiles); Renovate/Dependabot optional.

## 6. Environments

| Env | Purpose | Data |
|---|---|---|
| `dev` | Local Docker Compose in this repo | Synthetic fixtures only |
| `test` | Local automated verification (`make verify`, pytest on a throw-away `finsight_test` DB, isolated Playwright UAT stack) | Synthetic; ephemeral Postgres databases |
| `uat` | Same compose stack, separate DB volume, on your machine | Your redacted/real samples (kept outside git) |

### Local automated verification (replaces CI, owner decision 2026-11-01)
Finsight has **no CI/CD**: no GitHub Actions, remote runners, automated deployment pipelines or "CI green" criterion. The
same checks are mandatory locally, run with `make verify`, and their output is kept as gate evidence:

| Check | Command (inside `make verify`) |
|---|---|
| Backend unit, scenario, PostgreSQL integration and security tests | `pytest` (real Postgres; throw-away `finsight_test` DB) |
| Financial invariants — Hypothesis property tests | `pytest tests/test_properties.py` (example count via `FINSIGHT_HYPOTHESIS_EXAMPLES`) |
| Deterministic financial scenarios | S1–S8 in `tests/test_scenarios.py` + `docs/design/phase-1/verification/worked_examples.py` |
| Lint / types | `ruff`, `tsc --noEmit` |
| Security checks | `bandit`, `pip-audit`, `pnpm audit` |
| Browser UAT | `scripts/uat.sh` (Playwright, isolated stack, ledger audit afterwards) |
| Coverage | pytest + UAT combined (`coverage combine`) |

Nothing may be described as "CI green". Evidence lives in `docs/qa/evidence/phase-N/`.

Real statements and payslips **never** enter `dev`/`test` or git. Where and how the app is deployed is the owner's decision and outside this plan.

---

## 7. QA strategy

### 7.1 Test levels

| Level | Tool | What | Gate |
|---|---|---|---|
| Static | ruff, mypy (strict on `accounting/`), ESLint, tsc strict, Prettier | Lint, types | Gate blocker |
| Unit | pytest, Vitest | Pure functions, journal builders, matchers, calculators | Gate blocker |
| **Property-based** | Hypothesis | INV-01..09 on random txn streams (entries balance, idempotent re-import, no double counting, salary counted once, posted entries never mutated, reconciled cash lines never touched by corrections) | Gate blocker |
| **Scenario / acceptance** | pytest + YAML fixtures | AT-01..136 as given→when→then with expected ledger + reports | Gate blocker per phase scope |
| Integration | pytest + real Postgres (testcontainers) | Repos, migrations, constraints, concurrency | Gate blocker |
| API contract | schemathesis vs OpenAPI | Every endpoint against schema, auth required | Gate blocker |
| E2E | Playwright | Login, core flows, mobile viewport, dark mode | Gate blocker (full Playwright UAT run locally) |
| Accessibility (light) | axe-core via Playwright | Contrast/labels on core screens | Non-blocking report |
| **Parser tests** | pytest + synthetic per-bank fixture PDFs/CSVs/images | Each bank parser: detect, parse, reconcile; golden-file snapshots | Gate blocker |
| **Payslip parser & payroll validation** | pytest + synthetic payslips (PDF/PNG/JPEG) | Per-employer parser golden files; payroll validation rules (FR-INC-10); employer contributions never in cash (AT-85) | Gate blocker |
| **Statutory rules tests** | pytest, table-driven | Effective-date lookups, band tables (not %), ceilings, age categories, missing-rule behaviour (AT-98..102); each rule row carries source + review date | Gate blocker |
| **Extraction eval** | Custom harness | Per bank **and per tier** (parser / OCR / Claude) on ground truth: txn recall, precision, exact-amount accuracy, sign/direction accuracy, balance reconciliation pass rate, null-instead-of-guess rate, cost/statement | G2 Ph2+: thresholds §7.3 |
| AI behaviour eval | Golden Q&A set | Analyst answers cite records, no invented numbers, refuses when data missing | G2 Ph5 |
| Security baseline (lightweight) | gitleaks, pip-audit, npm audit, bandit + integration tests | Secrets in git, vulnerable deps, obvious code issues; gate/session/CSRF/throttle/document-access tests AT-79..81, AT-125..128 | Gate blocker; no High/Critical open |
| **Reconciliation & completeness** | pytest + synthetic statements with planted faults | Component-subtotal mismatch, broken running balance, missing page, duplicate row, compensating errors (AT-117..119) — each must route to review even when the final balance reconciles; and formats lacking optional fields must still pass (AT-131/132, no false rejections) | Gate blocker |
| Performance | pytest-benchmark / Locust | NFR-PERF | G2 Ph5 |
| Mutation (accounting core) | mutmut | Test strength on ledger + calculators | Score ≥ 80% (G2 Ph4+) |
| Export/import round-trip | pytest | Export → fresh DB → import → identical ledger & invariants | G2 Ph5 |

### 7.2 Coverage thresholds
- `accounting/`, `reconciliation/`, `forecasting/` (money logic): **≥ 95% branch**.
- Backend overall: ≥ 85% line. Frontend: ≥ 70% line on logic (hooks/utils), E2E for screens.
- Coverage is a floor, not a goal; scenario tests (AT-xx) are the real proof.

### 7.3 Extraction acceptance thresholds (proposed — confirm)
Reconciliation (balance equation + component subtotals + running balance) and completeness checks are **gates**; extraction accuracy is measured **separately** against ground truth (FR-IMP-08c/d). Per supported bank, for the **deterministic parser (T1/T0)**, on ≥ 3 ground-truth statements (Claude tier measured separately, informational):
- Transaction recall ≥ 99.5%, precision ≥ 99.5%
- Amount exact-match 100% on accepted rows; direction 100%
- Statement totals reconcile: 100% (else statement routed to review, never auto-posted)
- Any miss → bank stays "beta" (FR-ACC-04)
- **FR-IMP-22 KPI:** ≥ 90% of representative routine monthly statements from supported banks processed with **zero runtime AI calls** (tier telemetry per import; reported in each phase test report from Ph 2; first-seen layouts excluded)
- Drift events (FR-IMP-04f) counted and reported; zero Claude calls without approval on drifted known layouts (AT-121)

### 7.4 Test data
- Synthetic Malaysian fixtures (Maybank/UOB/Alliance/CIMB/RHB/TNG style) in `tests/fixtures/` — generated, no real PII.
- Synthetic Malaysian payslips (EPF/SOCSO/EIS/PCB/zakat, bonus month, split deposit) in `tests/fixtures/payslips/`.
- Ground-truth eval set from your redacted statements/payslips kept **outside git** (`~/.finsight-eval/`), path via env var. Not required for G0 (OI-07).

### 7.5 Code review
- Each PR: self-review checklist (below) + `/code-review` pass; findings fixed or justified before merge.
- Money-logic PRs additionally reviewed against `docs/accounting-model.md`; statutory-rule PRs against `docs/domain/malaysia-personal-finance.md` (source + effective date present).
- Auth/upload PRs: quick `/security-review` pass (lightweight; personal app).

**PR checklist**
- [ ] Req IDs listed; tests tagged
- [ ] Journal entries balance; no floats; Decimal/NUMERIC only
- [ ] No double counting path introduced (consumption / liability / cash)
- [ ] Every new figure traceable + explainable in UI
- [ ] Verified vs estimated labelled
- [ ] No statutory rate/table hardcoded in code (data only, effective-dated, source + review date)
- [ ] Posted entries never updated/deleted; corrections via reversal/reclassification (INV-08)
- [ ] State-changing endpoints CSRF-protected; document endpoints authenticated + `no-store`
- [ ] No secrets/PII in code, logs, fixtures
- [ ] Migration + downgrade tested
- [ ] Docs/CHANGELOG updated

---

## 8. Defect management

| Severity | Definition (finance-specific) | Release impact |
|---|---|---|
| **Sev-1** | Wrong money figure, unbalanced entry, double count, data loss, security/PII leak, auth bypass | Blocks release; fix immediately; add regression test |
| **Sev-2** | Feature broken, misclassification without wrong totals, import fails safely | Blocks phase G2 |
| **Sev-3** | Workaround exists, UX defect | Fix next iteration |
| **Sev-4** | Cosmetic | Backlog |

Every Sev-1/Sev-2 fix ships with a regression test referencing the defect ID.

---

## 9. Definition of Done

**Story / PR level**
Code + tests (tagged req IDs) + `make verify` passing + review addressed + docs updated + no new Sev-1/2.

**Phase level**
All in-scope `M` requirements traced to passing tests; invariants green; coverage met; security scans clean; test report written; UAT signed; release tagged.

**Product level**
SRS §6 (16 points) demonstrated in UAT on real (your) data.

---

## 10. Working agreement (Claude ↔ user)

1. Claude presents plan/design; **waits for go/no-go** before coding.
2. Claude builds in small PRs; reports test evidence (actual output), never claims done without it.
3. Failures, skipped tests, waivers reported plainly.
4. User performs UAT at each phase end with script provided.
5. Any requirement ambiguity → raised as open issue, not guessed.
