# Finsight — Personal Financial Health & Intelligence (Malaysia)

## What this is
**Finsight** is a **personal-only** (no customers), password-gated, web-based financial health and intelligence app for one Malaysian user. It is built around Malaysian financial products, institutions, payroll and spending, and must feel like one complete, ready-to-use app.

It is not an expense tracker. It must understand the **economic meaning** of every transaction across salary, banks, credit cards, eWallets, loans and BNPL.

Core problem: user lives on credit card float (salary pays last month's card, current spending goes back on card). Existing apps miscount things like card → Touch 'n Go reloads as spending.

**Final principle:** distinguish money I *receive*, *own*, *temporarily hold*, *spend*, *am owed*, and *owe*.

**Priority order:** Financial correctness > Security > Reliability > Explainability > UX > AI sophistication.

## Scope boundaries
- **In scope:** build + test the app in this repo; one command runs the full stack locally for dev/UAT.
- **Deployment is not a product requirement.** Don't ask about it, don't add deployment open issues/checklists/sign-offs, don't target Cloudflare Workers. Owner decides later.
- Personal app: no hardening programme (no TOTP, threat models, encryption-at-rest, PDPA work) — but keep the **lightweight security baseline**: CSRF on state-changing requests, `Secure`+`HttpOnly`+`SameSite` session cookies (Secure relaxable only for localhost dev), mandatory login throttling/lockout, documents only via authenticated `no-store` endpoints with opaque IDs.
- Don't overengineer: modular monolith, simple, documented, testable.

## Process (mandatory)
- **SRS:** `docs/SRS.md` (v0.6) — `FR-*`, `NFR-*`, `AT-*`, `INV-*`; open issues & accounting questions in §7.
- **Domain rules:** `docs/domain/malaysia-personal-finance.md` — `BR-*` business rules, official sources, effective dates, confidence labels [O]/[S]/[P].
- **SDLC/QA:** `docs/SDLC.md` v0.5 — gates G0–G4 (no CI; `make verify`), test levels, coverage, severities, PR checklist, DoD.
- **No implementation until user approves G0.** Then: no code for a phase before its G1 design is approved; no phase starts before previous passes UAT (G3).
- Every test tagged with requirement IDs; every PR lists IDs. Report real test output; never claim done without evidence.
- Requirement changes via change control (CR, user approval). Never remove/weaken approved requirements.

## Raw requirement sources
`docs/requirements/` (from ChatGPT share; superseded by SRS where they conflict):
- `00-consolidated-summary.md` (start here), `01-master-spec.md`, `02-loans-financing-bnpl.md`, `03-spending-wellness.md`, `04-claude-extraction-notes.md`, `05-master-spec-v1-baseline.md` (still holds unique reqs).

## Brand
- Logo `docs/brand/finsight-logo.png` (2000×667, transparent). Preserve aspect ratio.
- Colours: ink `#1A2024` ("Fin"), green gradient `#168663 → #0E7053` ("sight"). The "g" holds a 3-bar chart mark, used for the favicon/app icon.
- CLI and env prefix: `finsight`, `FINSIGHT_*`.

## Stack
- **Frontend:** Next.js, TypeScript, Tailwind, shadcn/ui, Lucide, Recharts. Responsive, light/dark, optional PWA.
- **Backend:** Python + FastAPI, SQLAlchemy, Alembic, background worker. PostgreSQL.
- **AI:** Anthropic Claude API (default Sonnet; Haiku for cheap classification; configurable). Structured outputs + schema validation. Global AI on/off.
- **Documents:** PDF (incl. password-protected — priority), CSV, PNG, JPEG. pdfplumber/PyMuPDF; OCRmyPDF + Tesseract (eng+msa).
- **Auth:** single password gate over every page, API route and uploaded file. Set/changed **on the server** via `finsight set-password` (Argon2id) or `FINSIGHT_PASSWORD_HASH`; no rebuild; change kills sessions; no default password.

## Document extraction — deterministic first, AI last
- Tiers: **T0** CSV → **T1** PDF text layer + per-bank/per-employer parser plugin (`detect()`/`parse()`) → **T2** local OCR + same parser → **T3** Claude vision (validated like parsers) → **T4** manual review.
- Validation decides pass/fail, not model confidence:
  - **Statements:** balance equation **and** component subtotals (fees, interest, refunds, reversals, BT, cash advances, instalments, adjustments) **and** running-balance continuity **and** completeness (pages, row counts, duplicates). Balance equation alone is insufficient; extraction accuracy is measured separately. Checks run **only for fields the issuer prints** (profile declares them); missing fields never reject a valid format; no balance anchor at all → user-confirmed review ("unanchored").
  - **Payslips:** Σ earnings = gross; Σ deductions = stated total; gross − deductions ± adjustments = net; YTD continuity.
- Works fully with **AI disabled** for any layout with a parser; AI off = zero outbound calls.
- Unknown layout → Claude only if AI on (`ask` by default). **Known layout that fails (drift) → never sent to Claude without explicit per-document user approval.**
- Target: ≥90% of routine monthly statements from supported banks with zero runtime AI calls (FR-IMP-22).
- Parser golden tests; layout-drift detection; no support claim until tests pass. Claude helps *write* parsers at dev time.

## Income & payslips (first-class)
- Payslip = evidence of gross + deductions; bank deposit = evidence of cash. Link them; **salary counted once**. Handles split deposits, timing, adjustments.
- Employee deductions (EPF, SOCSO, Lindung 24 Jam/SKBBK, EIS, PCB, zakat, advance recovery) are distinct from **employer contributions**, which are **never** spendable/cash/take-home.
- **Employee EPF always → `Asset:Retirement:EPF`** (never an expense, even with EPF tracking off; untracked = "unverified", outside liquid assets).
- **PCB = income tax withheld → tax expense**, not a recoverable asset; never inflates net worth; never final annual tax. Refund only when assessed.
- Payslip arriving after a provisional salary posting → **non-cash reclassification journal** under one correction ID; the reconciled bank deposit line is never reversed/duplicated/removed (INV-09); never edit history (INV-08); salary once (INV-07).
- Lindung 24 Jam (SKBBK): foreign workers mandatory; local workers voluntary from 2026-07-08 — never auto-apply to locals; payslip figure is truth. Forecasts and affordability use **expected net cash salary**, never gross.
- Manual income allowed for any month; multiple and irregular income sources.

## Statutory rules
- All rates, tables, ceilings, tax bands, reliefs: **effective-dated data with source + review date**, never hardcoded, never one year assumed.
- EPF = Third Schedule bands; SOCSO/SKBBK/EIS = PERKESO band tables (ceiling RM6,000 from 2024-10-01; SKBBK from 2026-06-01, voluntary for locals from 2026-07-08). **Never plain %.**
- Unverified items (YA2026 tax table, KWSP table rows, EIS table, provider fees) stay flagged and are not loaded — never guess (OI-14).
- Missing table or personal inputs → use the actual payslip value, or label the figure **Estimate**.
- Never infer tax-relief eligibility from merchant names. Zakat = tax rebate (not relief).

## Non-negotiable accounting rules
- Double-entry ledger; every entry balances; Decimal/NUMERIC only, never floats.
- Posted entries immutable; corrections via reversals; source provenance (document, page, raw text).
- Imports idempotent; reconciliation errors never silently accepted; no auto-plug of differences.
- **LLM never computes balances or posts entries.** Claude extracts/suggests; deterministic engine calculates; uncertain items → review queue. `null` for unknowns.
- Three reconciling views: accounting, personal-economic, cash-flow.
- Foreign currency: ledger uses **settled MYR** from statement; never invent FX rates; FX fee separate.
- Islamic financing: track economic principal, contractual obligation, unearned profit, ibra', lender settlement balance separately; ledger liability = economic principal + accrued profit due; treatment by contract type; no universal "= principal" rule; gaps vs lender figures shown, never plugged.
- Credit card minimum: verified statement figure wins; estimate = 5% of outstanding **+ EPP/BTP instalments + ABC instalment** (BNM PD 19 Dec 2025 para 13.1). Never 5%-only. Forecast keeps *actual payable* / *estimated minimum* / *planned payment* separate; billed instalments are inside the card payable and never added again.
- Money not yours vs yours-but-earmarked: third-party funds = liability (out of net worth); owned earmarked = asset sub-ledger (in net worth); unresolved incoming = cash **stays in bank asset**, offset in `Suspense:Unresolved-Ownership` (not income, no invented liability), net worth shown **provisional**. All excluded from spendable.
- Reporting period: default calendar month; salary-cycle optional; payday configurable, **never invented** (detect → suggest). Period changes never alter ledger.

## Canonical scenarios (must be tests)
- Card RM200 → TNG RM200: eWallet asset +200, card liability +200, **expense 0**. TNG parking RM8 → expense 8.
- Bank RM200 → card repayment: asset −200, liability −200, **no new expense**.
- Father sends RM3,000, law firm paid RM2,800: until classified the cash stays in the bank and ownership is **unresolved** (suspense, net worth provisional); once classified, either third-party held (liability) or owned earmarked gift (asset). The RM200 is excluded from spendable cash and never auto-income. User picks: return / retain / reclassify.
- ZUS RM60 on card, colleagues repay RM48: gross 60, reimbursement 48, **net personal 12**. Card liability stays 60 until repaid. The RM48 raises cash but is **not** auto-reserved for the card (optional allocation rules, default off).
- RM2,400 purchase → 12-month EPP at RM200: purchase recognised once; no double count.
- BNPL paid via credit card: liability moves to card, no second expense.
- SLoan disbursement = loan proceeds (fees deducted upfront = financing cost), not income. Mortgage instalment = principal + interest.
- Payslip + bank deposit = one salary. Employer EPF/SOCSO/EIS ≠ cash.
- Equal amounts alone never force a match.

## Banks / providers
Maybank (savings + AMEX/Mastercard) first, then UOB, Alliance, CIMB, RHB, TNG eWallet. Parsers are added as redacted samples arrive (OI-07, non-blocking).

## Conventions
- Never commit secrets, `.env`, real statements/payslips or real account numbers. Synthetic or redacted fixtures only.
- Currency MYR; locale en-MY.
- Small, tested milestones. No mock data or placeholder calculations presented as done.

## Code management (GitHub, owner 2026-11-09)
- Repo: **private** `github.com/areps/finsight` (`origin`). GitHub is the source of truth for code changes.
- Never commit directly to `main` (protected: no force push, no deletion). Every change: branch (`feat/…`, `fix/…`, `docs/…`, `chore/…`) → push → PR (template `.github/pull_request_template.md`: requirement IDs + local verify evidence) → **the owner merges** (squash; branch auto-deleted). Pull `main` after merge.
- Still **no CI/CD**: no GitHub Actions or remote runners. Verification stays local (`make verify`), evidence committed in the PR.
- Release tags (`v1.0.0-rcN`) are pushed with `git push origin --tags`. Never push `.env`, `data/`, backups or real documents; run `scripts/check-secrets.sh` before pushing.

## Status
- **G0 approved 2026-10-31** (SRS v0.5, SDLC v0.4, domain v0.3, AQ-01..06 accepted; OI-07/OI-14 non-blocking).
- **Phase 1 G1 design package rev 1.1** in `docs/design/phase-1/README.md` (+ `docs/architecture.md`, `docs/accounting-model.md` v1.1, `docs/design/commitments.md`, `docs/adr/`, `docs/qa/phase-1-test-plan.md`). **G1 APPROVED 2026-10-31** (CR-001..008 approved). **Phase 1 implemented.** G2 **conditionally approved** 2026-11-01 (Option A): code review, property tests, session/cookie tests, local evidence and RM500 reconciliation done — `docs/qa/phase-1-test-report.md` rev 2, `docs/qa/phase-1-code-review.md`, evidence `docs/qa/evidence/phase-1/`. **W-01 temporary waiver**: money-module coverage 94%, must reach ≥95% before Phase 2 G2 exit. G3: automated UAT passed; **owner accepted 2026-11-02** after hands-on testing. Phase 1 W-01 coverage now 97% (met).
- **Phase 2 G1 APPROVED 2026-11-01** (GO with clarifications C1–C5): `docs/design/phase-2/README.md` (+ §12 as-built notes). Built: `routes.py` split into `<module>/router.py`; `finsight/imports/` (upload, server-side PDF decrypt with temporary working copy, worker, T0–T4, validation, review, matching, dedupe, correction workflow, card cycles, payslips, FX rows); migrations 0005/0006; review UI `/imports`. Interim results `docs/qa/phase-2-test-report.md`. **Not done:** FR-STAT engine / FR-INC-11 cross-check, real bank/employer parsers (no redacted samples, OI-07), cross-check mode (FR-IMP-04d), FR-DATA/FR-ONB-05. Phase 2 G2 not yet requested.
- Synthetic layouts `reference.*` and `csv.generic.*` are never claimed as bank support (`supported=False`). OCR: `make verify` fails if Tesseract is missing (C4). Dev Mac has `eng+msa` (tesseract-lang installed 2026-11-01).
- **No CI/CD** (owner decision 2026-11-01): no GitHub Actions, remote runners, deploy pipelines or "CI green" claims. Mandatory local verification instead: `make verify` (pytest + Postgres integration, Hypothesis properties, S1–S8, ruff/tsc, bandit/pip-audit/pnpm audit, secrets scan, Playwright UAT, combined coverage); keep output in `docs/qa/evidence/phase-N/` as G2 evidence.
- UAT is automated with Playwright (owner preference). Set `PYTHONPATH=apps/api/src` when running Python tools (macOS hides .pth files; Python 3.14 skips them).
- Executable numerical spec: `docs/design/phase-1/verification/worked_examples.py` (S1–S8) — must keep passing; port to tests in Phase 1.
- Unknown loan split → 9200 *payments awaiting allocation*, never principal (INV-12). Commitments never post to the ledger (INV-10). Gross merchant spending comes from events (`gross_amount` + portions), not expense postings (INV-11). INV-09 is split: 09a classification (no cash lines), 09b reconciled cash never reversed, 09c audited reversal of wrong manual entries allowed.
- Key design choices: modular monolith; only `ledger.service` writes journals; DB triggers enforce balance + immutability; fund-tag dimension on liquid postings for earmarks/held/unresolved (9100 suspense, net worth provisional); card figures stored/derived separately.
- Phase 3 now includes basic spending categorisation, monthly spending breakdown and actual cash flow; Phase 5 = advanced forecasting, insights, coaching, simulations.
- **Phases 3 & 4 built 2026-11-02 under an owner-authorised gate waiver** (owner: "skip all my manual tests … finish up till Phase 4"; G1/G3 order waived, *not* accepted). Merged into main (`d8f97a6`); `make verify` PASS on Phases 1–4 combined; money-coverage gate now includes Phase 3/4 money modules. Per-requirement status + gaps: `docs/qa/phase-3-4-status.md`. Phase 2 G2 owner conditions C2–C4 built (owner row validation, Alliance per-card attribution, waiver proposals `docs/qa/phase-2-waiver-proposals.md` — proposed only). **Phase 3/4 G2 conditionally approved by the owner 2026-11-04** (approved with changes; C-34-9 card minimum, AT-43 BNPL↔card and FR-LOAN-07/09 net worth checks met; C-34-1..8,10 tracked to Phase 5 — `docs/qa/phase-3-4-g2-package.md`). **Phase 3/4 G3 NOT recorded.** Real parsers stay supported=False until owner-verified accuracy. Never record approvals for the owner without their explicit instruction. Migration chain: 0009 → 0010 → 0101 → 0201 → 0301 → 0401.
- **Phase 5 G1 approved 2026-11-04** (slices 5a → 5b → 5c → 5d; `docs/design/phase-5/README.md`). **5a built** (`finsight/forecast/`, `/forecast`, home "until payday" + health, buffer RM500 in Settings, salary dashboard, migration 0401): `make verify` PASS on `a175514` (289 tests, UAT 47/47, money 95%). Owner 5a checklist `docs/qa/phase-5a-uat-checklist.md`. Salary projected only from ≥3 months of net pay matched to deposits (shared by credit float/debt calendar). 5c must include attachment analysis with explicit consent before sending to Anthropic. Verified baseline tag `baseline-p34-g2`.
- **Phase 5b built** (`finsight/budgets/` budgets, goals, alerts, reviews; `forecast/scenarios.py`; /budgets, /reviews; migrations 0501/0502). **Phase 5b G2 conditionally closed by the owner 2026-11-04**; `make verify` PASS on `069a0dd` (303 tests, UAT 52/52, money 95%) — `docs/qa/phase-5b-report.md` (tracked limits: weekly/merchant budgets, FR-SPEND-06 behaviour detection, stop-cards scenario). **5a/5b G3 NOT recorded.** **Phase 5c G1 approved with changes 2026-11-06 and built** (`finsight/assistant/ask.py`, /ask, migration 0601, openpyxl): `make verify` PASS on `5fbac0d` (320 tests, UAT 55/55, money 95%) — `docs/qa/phase-5c-report.md`; **5c G2 conditionally closed by the owner 2026-11-09** (consent/no-resend and record+field attribution fixed in `495756f`; verify PASS 323 tests, UAT 55/55, money 95%); live AI still unverified (C-45-1 / W-P2-08). 5a/5b/5c G3 NOT recorded. Migration chain ends 0501 → 0502 → 0601.
- **CR-009 approved 2026-11-02**: AI chat assistant drafting setup + manual transactions (confirm-before-save), **Phase 4.5 G1 approved and built 2026-11-02**: `finsight/assistant/` (drafts only → confirm via domain services; row-locked idempotent confirm; immutable `chat_confirmation`; shared AI cap; secrets scrubbed; minimum context), `/assistant` page, migration 0301; `make verify` PASS on `5158ddb` — report `docs/qa/phase-4-5-report.md`. **Phase 4.5 G2 conditionally approved by the owner 2026-11-03** (C-45-1 live Claude test outstanding until AI enabled = W-P2-08; C-45-2/3 accepted limits); G3 not requested. **Phase 2 G2 closed 2026-11-02** (owner; conditional, waivers W-P2-01..08 approved — items stay open and tracked).
- **RC1 (1.0.0-rc.1) prepared 2026-11-09** (owner: feature freeze, ship RC1 **with working AI**). Report `docs/release/RC1.md`; one owner checklist `docs/qa/rc1-acceptance-checklist.md`; verify on `2b8c070` (331 tests, UAT 55/55, money 95%; secrets scan fixed in `6ddb5fb`). **Phase 5d FROZEN** (as-of, export → backlog; FR-TAX-01..03 owner-excluded). **CR-010** (owner): Anthropic-compatible custom endpoint `FINSIGHT_AI_BASE_URL`, Settings model discovery/choice/test, statement reading local / AI only / AI + full-OCR cross-check (amounts only); OpenAI-compatible deferred. Live AI (`make live-ai-check`, synthetic, `finsight_livecheck`) 6/6 on rootsys.cloud · glm-5.3 — api.anthropic.com/Claude still untested. Everyday use = Docker stack: `make start/stop/status/backup/restore`. Tests/UAT/verify refuse non-disposable DB names; verify is locked to one run. **All G3 (P3/4, 5a, 5b, 5c) still NOT recorded.**
- **RC2 (1.0.0-rc.2) 2026-11-09, tag `v1.0.0-rc2` on `f06f4f5`**: Ask + CR-009 Assistant combined into one **AI assistant** page (drafts inline, owner confirms; drafting context = CR-009 minimum). Verify PASS (332 tests, UAT 56/56, money 95%); live AI 7/7. Notes `docs/release/RC2.md`. G3 still NOT recorded.
