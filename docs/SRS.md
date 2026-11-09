# Finsight — Software Requirements Specification (SRS)

| | |
|---|---|
| Version | 0.6 — G0 baseline v0.5 + **change control CR-001..CR-008, all approved at G1 (2026-10-31)** |
| Date | 2026-10-31 |
| Changes in 0.6 | Change register §9: CR-001/002 approved (manual card tracking; manual set-aside/reimbursement flows → Ph 1); CR-003 loan payments awaiting allocation; CR-004 automatic commitment discovery (FR-COM); CR-005 manual commitments Ph 1; CR-006 gross vs personal spending event model; CR-007 event↔journal links + reported figures; CR-008 precise cash-evidence invariants, EPF reconciliation, formal suspense reporting. AT-137..169, INV-09a/b/c, INV-10..12. |
| Changes in 0.5 | Final G0 clarifications: AQ-06 unresolved funds stay in bank assets (suspense clearing, provisional net worth, no invented liability); AQ-02 linking preserves reconciled deposit (non-cash reclassification only); reconciliation checks conditional on fields the issuer prints; Lindung 24 Jam voluntary for local / mandatory for foreign workers, payslip authoritative; card forecasts separate actual vs estimated minimum, instalments counted once. New AT-129..136. |
| Changes in 0.4 | G0 review corrections (11 items): AQ-01/02 rewritten; statement reconciliation strengthened + completeness checks; Islamic financing 5-figure model; drift → explicit approval before Claude; BNM minimum repayment (PD para 13.1) incl. EPP/BTP/ABC; basic spending + actual cash flow moved to Phase 3; lightweight security baseline (CSRF, Secure cookies, mandatory throttle, protected documents); ≥90% no-AI target; third-party vs owned earmarked funds; Lindung 24 Jam (SKBBK) + verified statutory sources. New AQ-06; AT-111..124; INV-07/08. |
| Changes in 0.3 | Name **Finsight** + brand; deployment removed from product reqs; formats PDF/CSV/PNG/JPEG; new **Income & Payslip** module (`FR-INC`), **effective-dated statutory rules** (`FR-STAT`), optional tax tracking (`FR-TAX`), foreign currency (`FR-FX`), reporting period/payday (`FR-PER`), onboarding (`FR-ONB`), branding (`FR-BRAND`); OI-03/04/05/06/08/10/12/13 closed; Malaysian domain review (`docs/domain/malaysia-personal-finance.md`) |
| Changes in 0.2 | Personal-only scope; hardening & deployment out of scope; server-side changeable password gate; deterministic-first statement extraction (AI fallback only); PDPA dropped; phases 6 → 5 |
| Owner / Approver | Product owner (user) |
| Sources | `docs/requirements/01`–`05` (ChatGPT share 6ae5bd8d); user decisions in chat (v0.2, v0.3); `docs/domain/malaysia-personal-finance.md` |

## How to read this

- Every requirement has a stable ID (`FR-LED-03`). Tests, PRs and commits reference these IDs (see `docs/SDLC.md` traceability).
- **Priority** (MoSCoW): **M** = Must (MVP / phase exit blocker), **S** = Should, **C** = Could, **W** = Won't (this release).
- **Ph** = delivery phase (1–5, see §5).
- **Src** = source doc: `01` master revised, `02` loans/BNPL, `03` spending/wellness, `04` Claude extraction notes, `05` master v1 baseline, `U` = user's own words in chat, `A` = **added by Claude** (gap I found — not in source; verify).
- **Status of each requirement** (as requested for G0):
  - **Approved baseline** — anything sourced from `01`–`05` or `U` (your instructions). Becomes approved at G0 sign-off.
  - **`V` = assumption requiring later verification** — regulatory values or provider terms (see domain doc confidence labels [S]/[P]) and Claude-added items. Allowed into design, but must be verified before the rule is encoded/tested.
  - **Optional enhancement** — priority **C**. Not required for any phase exit.
- `BR-*` IDs = business rules in `docs/domain/malaysia-personal-finance.md`; they are part of this SRS by reference.
- Priorities and phases are Claude's proposal; challenge anything at G0.

---

## 1. Product overview

### 1.1 Problem (user's words)
> "i always fully use my credit card … utilized whole salary for credit card, then next month also the same, im surviving with credit card … topping up touch ngo with credit card, that shouldnt count as paying, it should count as transfers … all financial health apps sucks at this"

### 1.2 Goal
**Finsight** — a single-user, password-gated, web-based personal financial health & intelligence application designed around Malaysian financial products, institutions, payroll practices and consumer spending. It must feel like one complete, ready-to-use application — not a set of technical modules. It understands the **economic meaning** of every transaction and shows genuine financial position, spending, commitments, credit dependence, cash-flow forecast and progress.

### 1.3 Core questions the app must answer (Src 01 §1; Q17–18 added 0.3)
| ID | Question |
|---|---|
| Q01 | How much money do I actually own? |
| Q02 | How much cash is genuinely available for personal use? |
| Q03 | How much money in my accounts belongs to someone else / is earmarked? |
| Q04 | How much am I personally spending after reimbursements and shared payments? |
| Q05 | How dependent am I on credit cards? |
| Q06 | Am I living on credit card float despite paying statements in full? |
| Q07 | What is my true monthly cash flow? |
| Q08 | What are my fixed monthly commitments? |
| Q09 | Which subscriptions and bills are recurring? |
| Q10 | What are my active EPP, IPP, balance transfers and other instalment plans? |
| Q11 | How much do I owe in total and per month? |
| Q12 | Will my next salary cover my upcoming payments? |
| Q13 | What is my projected cash position after salary, bills and repayments? |
| Q14 | Which expense categories are increasing? |
| Q15 | Am I improving financially month by month? |
| Q16 | What spending is genuinely mine vs money handled on behalf of others? |
| Q17 | What is my gross salary, what is deducted (EPF, SOCSO, EIS, PCB, zakat), and what do I actually take home? *(new 0.3)* |
| Q18 | How has my salary, bonus and overtime changed over time? *(new 0.3)* |

Plus (Src 03): *"Why did it happen, what does it mean, what should I change, and am I actually improving?"*

### 1.4 Guiding principle & priority
- Distinguish money I **receive / own / temporarily hold / spend / am owed / owe**.
- **Financial correctness > Security > Reliability > Explainability > UX > AI sophistication.**
- Unacceptable: pretty dashboard with wrong accounting; AI that invents numbers; importer that silently duplicates.

### 1.5 Users & scope
- **Personal-only system.** One user (owner). No customers, no public registration, no multi-tenant SaaS (W).
- Currency MYR. Malaysian institutions.
- **In scope:** develop and test the application in this repo; runnable locally for development and UAT.
- **Not a product requirement:** deployment, hosting, network gating, TLS, infrastructure backups, production hardening, PDPA/compliance. The owner decides later. No requirement, open issue or sign-off in this SRS depends on deployment. Native Cloudflare Workers compatibility is explicitly **not** required.

### 1.6 Identity & brand
- Official name: **Finsight**. Logo: `docs/brand/finsight-logo.png` (2000×667, transparent). "Fin" in ink `#1A2024`, "sight" in green gradient `#168663 → #0E7053`; the "g" bowl holds a 3-bar chart mark.
- Requirements in `FR-BRAND`.

---

## 2. Functional requirements

### 2.1 Password gate — `FR-AUTH` (Src 05 §3, U: "gated by password that is changeable in server")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-AUTH-01 | Whole website gated by a password; no page, API route or uploaded file accessible before login. | M | 1 |
| FR-AUTH-02 | Single password, single user; no registration, no usernames required. | M | 1 |
| FR-AUTH-03 | **Password changeable on the server without code changes or rebuild** — via a CLI command (`finsight set-password`) that stores an Argon2id hash; env-var hash (`FINSIGHT_PASSWORD_HASH`) supported as alternative. No default/hardcoded password; app refuses to start without one. | M | 1 |
| FR-AUTH-04 | Changing the password invalidates all existing sessions. | M | 1 |
| FR-AUTH-05 | Session cookie: `HttpOnly`, `SameSite=Lax` (or Strict), **`Secure` by default** (only relaxable by explicit dev flag for `http://localhost`); configurable idle/absolute expiry; logout; session ID rotated at login. | M | 1 |
| FR-AUTH-06 | **Mandatory** authentication throttling: progressive delay + temporary lockout after repeated failures (defaults: 5 failures → 15-min lockout, configurable); applies to login and `set-password`-adjacent endpoints; failures logged without the password. | M | 1 |
| FR-AUTH-11 | **CSRF protection** on every state-changing request (synchronizer/double-submit token + Origin/Referer check); GET is side-effect free. | M | 1 |
| FR-AUTH-07 | Configurable public base URL (so links/cookies work wherever the owner runs it). | S | 1 |
| ~~FR-AUTH-08~~ | ~~TOTP 2FA~~ | W | — |
| ~~FR-AUTH-09~~ | ~~Offline recovery mechanism~~ — recovery = run `set-password` on server. | W | — |
| ~~FR-AUTH-10~~ | ~~Security audit log~~ | W | — |

### 2.2 Accounts & institutions — `FR-ACC` (Src 05 §4, 01 §4)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-ACC-01 | Manage owned accounts: savings, current, credit card, eWallet, loan, BNPL, investment (ASB, EPF optional), property. | M | 1 |
| FR-ACC-02 | Institutions priority: Maybank (accounts, AMEX, Mastercard), UOB cards, Alliance cards, CIMB, RHB, TNG eWallet. | M | 2 |
| FR-ACC-03 | Modular adapter architecture — add banks/eWallets without core rewrite. | M | 2 |
| FR-ACC-04 | Don't claim support for a bank until its adapter is tested. | M | 2 |
| FR-ACC-05 | Store masked account identifiers only. | M | 1 |

### 2.3 Double-entry ledger — `FR-LED` (Src 01 §3, 05 §6)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-LED-01 | Double-entry ledger in PostgreSQL. | M | 1 |
| FR-LED-02 | Decimal-safe arithmetic; no floats. | M | 1 |
| FR-LED-03 | Every posted journal entry balances. | M | 1 |
| FR-LED-04 | Account classes: assets, liabilities, equity, income, expenses, receivables, payables, earmarked funds, deferred/future obligations, financing costs, **suspense/clearing (unresolved ownership)** — suspense is neither income nor liability and is always reported as its own line. | M | 1 |
| FR-LED-05 | Posted history never silently deleted; corrections via reversals; audit trail. | M | 1 |
| FR-LED-06 | Every figure traceable to ledger entries and source (document, page, raw text). | M | 1 |
| FR-LED-07 | Three reconciling perspectives: **accounting**, **personal economic**, **cash-flow** — distinct definitions, must reconcile. | M | 1 (acct), 5 (others) |
| FR-LED-08 | Card principal repayment reduces cash + liability; not an expense; still affects cash flow. | M | 1 |
| FR-LED-09 | View position on any historical date ("as-of"). | S | 5 |
| FR-LED-10 | **Event ↔ journal links** (CR-007): one real-world event may link to many journals over time (primary, classification, allocation, correction, settlement, reversal, breakdown) and a journal may serve several events; full history viewable. | M | 1 |
| FR-LED-11 | **Cash evidence status** per cash posting, append-only: unverified_manual → user_confirmed → statement_reconciled (CR-008); governs which corrections are allowed (INV-09a/b/c). | M | 1 |
| FR-LED-12 | **Reported figures** (bank/lender/EPF-stated balances, settlement quotes, contractual obligations, unbilled charges) stored separately with date and source, compared with the ledger, **never posted** (CR-007). | M | 1 |

### 2.4 Manual entry & transactions — `FR-TXN` (Src 01 §11, 05 §7)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-TXN-01 | Manual transaction entry (incl. cash). | M | 1 |
| FR-TXN-02 | Transaction types: expense, income, transfer, card repayment, refund, reversal, fee, interest, instalment payment, reimbursement, pass-through, loan proceeds. | M | 1 |
| FR-TXN-03 | Split one transaction into portions (personal / third-party / categories). | M | 3 |
| FR-TXN-04 | Override category; remember user-confirmed merchant categorisation. | M | 3 |
| FR-TXN-05 | Classification explainable (e.g. "internal transfer because matching RM200 TNG reload within tolerance"). | M | 3 |
| FR-TXN-06 | Never auto-classify every card charge as an expense. | M | 1 |

### 2.5 Statement import & extraction — `FR-IMP` (Src 05 §5, 01 §9, 04, U: "don't prefer to be dependent on AI to do text extraction")

**Extraction strategy — deterministic first, AI last.** Each statement goes through tiers in order. Next tier runs only if the previous one fails or can't reconcile. The statement's own totals (opening + credits − debits = closing; card: previous + purchases − payments = new balance) decide pass/fail — not a model's confidence.

| Tier | Method | Runs where | Use |
|---|---|---|---|
| T0 | **Structured data** — CSV from bank or eWallet app | Local | Preferred whenever the bank offers it |
| T1 | **PDF text layer + per-bank deterministic parser** (pdfplumber/PyMuPDF word coordinates, table rules, regex) | Local | Default for digital e-statements (most Malaysian bank PDFs have a text layer) |
| T2 | **Local OCR** (OCRmyPDF/Tesseract eng+msa) then same per-bank parser | Local | Scanned/image PDFs, screenshots |
| T3 | **Claude** (vision PDF/image + structured output) | Cloud | Unknown layout (AI enabled; auto or ask per setting). **Known layout that failed (drift): only after explicit user approval for that document.** |
| T4 | **Manual entry / correction** in review UI | Local | Anything still unresolved |

| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-IMP-01 | Upload after login only: **PDF (incl. password-protected), CSV, PNG, JPEG/JPG**. File validated (type, size, magic bytes) and stored outside web root. XLSX = C. | M | 2 |
| FR-IMP-01a | **PDF is the priority format** — most of the owner's statements are PDF; T1 parser quality is the main extraction investment. | M | 2 |
| FR-IMP-02 | Detect document type (**bank statement, card statement, eWallet statement, payslip, loan/financing document, other**) + institution/employer (deterministic fingerprints first: header text, layout markers; Claude fallback). | M | 2 |
| FR-IMP-03 | Locally decrypt password-protected PDFs (password entered at upload or saved per bank in settings). | M | 2 |
| FR-IMP-04 | Tiered pipeline T0→T4 above; tier used is recorded per statement and per row. | M | 2 |
| FR-IMP-04a | Per-bank parser plugin interface: `detect()`, `parse()` → common statement schema. Parsers are plain code with fixture tests; adding a bank = add a plugin. | M | 2 |
| FR-IMP-04b | **Works fully with AI disabled** for any bank that has a parser (T0–T2 + T4). | M | 2 |
| FR-IMP-04c | Claude output (T3) validated with the same schema + reconciliation checks as parsers; never trusted on its own. | M | 2 |
| FR-IMP-04d | Optional **cross-check mode**: run parser and Claude on same statement, show row-level diffs for review. Used during parser development and on demand. | S | 2 |
| FR-IMP-04e | **AI-assisted parser authoring (dev-time):** when a new layout appears, Claude helps write a new deterministic parser from a redacted sample; parser then runs locally forever. AI at build time, not run time. | S | 2 |
| FR-IMP-04f | **Layout drift:** if a previously supported parser fails detection/validation, mark "layout may have changed", stop, and **require explicit per-document user approval before sending that document to Claude** — even when AI is enabled. Options shown: send to Claude / enter manually / wait for parser fix. | M | 2 |
| FR-IMP-04g | **Unknown layouts** (no parser claims the document) may go to T3 automatically **only if AI is enabled**; setting `unknown_layout_ai = auto | ask` (default **ask**). With AI off → T4. | M | 2 |
| FR-IMP-05 | Extract fields: bank, account type, masked ID, period, issue date, due date, previous/opening/closing balance, minimum payment, statement balance, current outstanding, credit limit, available credit, purchases, cash advances, interest, fees, payments, refunds, reversals, instalments, txn date, posting date, description, debit/credit, currency. | M | 2 |
| FR-IMP-06 | Unknown fields → `null` + review flag. Never fabricate. | M | 2 |
| FR-IMP-07 | Preserve raw description non-destructively + source page. | M | 2 |
| FR-IMP-08 | Independent validation: totals reconcile, signs, debit/credit direction, broken rows, missing pages, unsupported layouts, currency. | M | 2 |
| FR-IMP-08a | **Bank/eWallet reconciliation:** opening + Σ credits − Σ debits = closing (when opening/closing are printed), **and** per-row running balance continuity **only where the statement prints running balances**; fees, interest/hibah/profit credits, reversals, returned items, standing-instruction charges included as typed rows. | M | 2 |
| FR-IMP-08b | **Card reconciliation:** previous balance + purchases + cash advances + cash-advance fees + other fees/charges + finance charges/interest/profit + late charges + EPP/BTP/ABC instalments billed + balance transfers in + debit adjustments − payments − refunds − reversals/chargebacks − credit adjustments − rebates/cashback = new balance. Each component typed per row; **where the statement prints** a summary box or subtotals, each printed component total must match, not just the final balance. | M | 2 |
| FR-IMP-08c | **Balance equation is necessary but insufficient.** Separate **completeness checks**: page count/sequence continuity (where pages are numbered), all transaction-section pages parsed, row count vs printed count (where printed), every row date within period (or flagged as prior-period posting), no duplicate rows, no orphan text lines resembling transactions, per-section subtotals, compensating-error detection (sum matches but component subtotals don't). Any failure → review, never auto-post. | M | 2 |
| FR-IMP-08d | **Extraction accuracy measured separately** from reconciliation via the eval harness (FR-IMP-18): per-field accuracy (date, amount, direction, description) against ground truth — a reconciled statement can still be inaccurate. | M | 2 |
| FR-IMP-08f | **Conditional checks, no false rejections:** each bank/format profile declares which fields its issuer prints (opening/closing, running balance, component subtotals, row count, page numbering). Checks run **only for fields present**; a missing field never fails validation. Every import stores a **validation report** listing checks *passed / failed / not applicable (field not printed)*. | M | 2 |
| FR-IMP-08g | **Minimum acceptance bar:** a statement auto-posts only if every applicable check passes **and** at least one balance-anchored check exists (balance equation, running balance, or continuity with the adjacent statement's closing/opening balance). Formats with no balance anchor at all (e.g. some CSV exports) are still accepted, via **user-confirmed review** and labelled "unanchored", never rejected outright. | M | 2 |
| FR-IMP-08e | Statement-specific adjustments (e.g. "adjustment", "rounding", "prior-period correction") captured as typed rows, never silently absorbed. | M | 2 |
| FR-IMP-09 | Duplicate statement/transaction detection; imports idempotent. | M | 2 |
| FR-IMP-10 | Validation failure → never silently accepted. | M | 2 |
| FR-IMP-11 | Review UI: source PDF side-by-side with extracted rows; edit before posting. | M | 2 |
| FR-IMP-12 | Only accepted, verified transactions post to ledger. | M | 2 |
| FR-IMP-13 | Record user corrections for improving extraction rules; no silent fine-tuning on sensitive docs. | S | 2 |
| FR-IMP-14 | Background processing for extraction. | M | 2 |
| FR-IMP-15 | Financing documents: housing loan, ASBF, personal loan statements, loan agreements, BNPL records, EPP/IPP notices, settlement quotations, screenshots. | S | 4 |
| FR-IMP-16 | Don't assume a loan statement's outstanding = principal (separate principal, accrued, unbilled, future charges). | M | 4 |
| FR-IMP-17 | Provider-swappable extraction (replace Claude without redesigning accounting). | S | 2 |
| FR-IMP-18 | Extraction accuracy evaluation harness against manually verified ground-truth statements — measured **per tier** (parser vs OCR vs Claude). | M | 2 |
| FR-IMP-19 | Does NOT scrape online banking or store banking passwords. | M | all |
| FR-IMP-20 | Validation rules are **document-type specific**: statements reconcile balances & totals (FR-IMP-08); payslips use payroll validation (FR-INC-10). | M | 2 |
| FR-IMP-22 | **Measurable target:** once parsers for the owner's banks are supported, **≥ 90% of representative routine monthly statements** (owner's regular statements from supported banks, excl. first-seen layouts) are processed with **zero runtime AI calls**. Measured monthly by tier telemetry + eval harness (SDLC §7.3). | M | 2 |
| FR-IMP-21 | No support claim for a layout until its parser passes golden tests (FR-ACC-04); unsupported layouts still usable via T3/T4. Parser availability depends on samples (OI-07, non-blocking). | M | 2 |

### 2.5a Income & Payslip Intelligence — `FR-INC` (U v0.3 §4, §6; domain §1–4) — **first-class module**
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-INC-01 | Income sources: multiple employers/sources, irregular income, side income; each with type (salary, bonus, commission, freelance, rental, dividend, other). | M | 1 |
| FR-INC-02 | **Manual income entry** for any month (gross optional, net required), incl. months without payslips. | M | 1 |
| FR-INC-03 | **Upload payslips** (PDF, PNG, JPEG) after login; same tiered pipeline: T1 per-employer payslip parser → T2 local OCR → T3 Claude → T4 manual. | M | 2 |
| FR-INC-04 | Extract **earnings**: basic, fixed allowances, variable allowances, overtime, bonus, commission, claims/reimbursements, arrears, other earnings; taxable vs non-taxable where identifiable; gross. | M | 2 |
| FR-INC-05 | Extract **employee deductions**: EPF, SOCSO (invalidity), **Lindung 24 Jam / SKBBK** (from 1 Jun 2026; **voluntary for local/Malaysian workers from 8 Jul 2026, mandatory for foreign workers**; participation tracked per income source; never auto-applied to local workers — payslip figure is source of truth, BR-SOC-03/04), EIS, PCB/MTD, zakat, loan/salary-advance recovery, other deductions. | M | 2 |
| FR-INC-06 | Extract **employer contributions**: EPF, SOCSO, EIS, other identifiable employer-funded benefits. | M | 2 |
| FR-INC-07 | Employer contributions **never** counted as spendable salary, bank cash or take-home income (BR-PAY-01). | M | 2 |
| FR-INC-08 | Zakat via payroll recorded as zakat (religious obligation, tax-rebate-eligible flag user-confirmed), not as generic deduction (BR-TAX-06). | M | 2 |
| FR-INC-09 | Preserve payslip's own totals (gross, total deductions, net, taxable/non-taxable subtotals, YTD) verbatim alongside line items. | M | 2 |
| FR-INC-10 | **Payroll validation** (replaces statement reconciliation for payslips): Σ earnings = stated gross; Σ employee deductions = stated total deductions; gross − deductions ± adjustments (reimbursements, non-cash benefits, rounding) = stated net; YTD(n) = YTD(n−1) + current where both present. Fail → review, never auto-post. | M | 2 |
| FR-INC-11 | **Statutory cross-check** (warn-only): compare EPF/SOCSO/SKBBK/EIS on payslip vs effective-dated tables (FR-STAT), using the income source's worker status and SKBBK participation; flag mismatch as "check with HR", never overwrite payslip value. | S | 2 |
| FR-INC-21 | **EPF reconciliation (B4):** an official EPF balance is compared with Finsight's EPF ledger, not added to it. Only explained differences are posted (employer contributions when tracking is on, dividends, withdrawals, transfers, a pre-Finsight opening balance, other legitimate adjustments), **each with supporting evidence or explicit user confirmation — never inferred**. Unexplained differences stay a memo until the user decides; account marked verified as of the statement date. Contributions never duplicated. | M | 1 (manual entry) |
| FR-INC-22 | Payroll-recovered amounts (employer advances, PTPTN, cooperative loans) reduce the relevant liability inside the salary breakdown — never expenses. | M | 1 |
| FR-INC-23 | Payslip revisions and salary adjustments for the same period replace the previous breakdown via a non-cash correction group; arrears recorded in the period paid; income never duplicated. | M | 1 |
| FR-INC-20 | Income source profile stores **worker status** (local / foreign) and **SKBBK participation** (opted_in / opted_out / unknown / mandatory), effective-dated; inferred from payslips, editable by user. | M | 2 |
| FR-INC-12 | Bonus/commission/arrears months handled: separate line, trend tracked; no assumption that they recur. | M | 2 |
| FR-INC-13 | User corrects any extracted value before posting; corrections recorded (FR-IMP-13). | M | 2 |
| FR-INC-14 | **Employee EPF always posts to `Asset:Retirement:EPF`** — a distinct retirement category, **never an ordinary expense** (BR-EPF-03/05). Optional **EPF balance tracking** (off by default) adds: employer contributions (non-cash), dividends, withdrawals, Persaraan/Sejahtera/Fleksibel split, reconciliation to EPF statements. Untracked → shown as "Retirement (EPF, unverified)" separate from liquid assets and net-worth headline. Fleksibel shown "accessible", never spendable. | M (posting) / S (tracking) | 2 / 4 |
| FR-INC-15 | PCB = **income tax withheld**, posted as tax expense for the period (BR-TAX-01a); **not** a recoverable asset, never inflates net worth; never presented as final annual tax. Refund recognised only when assessed/filed; balance payable when assessed. | M | 2 |
| FR-INC-16 | **Salary ↔ bank deposit linking:** payslip = evidence of gross & deductions; bank credit = evidence of cash. Linking **never alters, reverses, duplicates or removes the reconciled bank transaction** — corrections are non-cash reclassifications only (BR-PAY-05). Auto-suggest link by employer name/amount/date window (wage period end → +7 days, BR-PAY payment timing); support timing differences, adjustments, split deposits (multiple accounts), partial; **salary counted once**. Unlinked difference shown. | M | 3 |
| FR-INC-17 | Expected **net cash salary** per source for forecasting: from confirmed recurring pattern (payslips/deposits) or manual; gross never used for affordability. | M | 3 |
| FR-INC-18 | Salary dashboard: gross, total employee deductions, net, employer contributions, effective deduction % (each statutory item and total), take-home, month-over-month and YoY changes, bonus/OT trends, YTD earnings & deductions where documents support. | M | 5 |
| FR-INC-19 | Payslips without a parser still usable (T3/T4); no layout claimed supported until golden tests pass. | M | 2 |

### 2.5b Statutory rules engine — `FR-STAT` (U v0.3 §5)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-STAT-01 | All statutory rates, contribution tables, ceilings, thresholds, tax bands, reliefs and rebates stored as **effective-dated data** (`effective_from`, `effective_to`, `source_url`, `reviewed_on`, `confidence`), not code. | M | 2 |
| FR-STAT-02 | **No single year hardcoded**; lookup always by transaction/pay-period date. Missing period → "rule not loaded" → estimate disabled. | M | 2 |
| FR-STAT-03 | EPF via Third Schedule bands (≤ RM20,000), SOCSO/EIS via PERKESO band tables — **never plain percentage** (BR-EPF-01, BR-SOC-01). | M | 2 |
| FR-STAT-04 | Where official table/method or personal inputs (reliefs, TP1, prior employer TP3) are unavailable → use **actual payslip deduction**, or show value as **Estimate** with inputs listed. | M | 2 |
| FR-STAT-05 | Never claim PCB = final annual tax (BR-TAX-01). | M | 2 |
| FR-STAT-06 | Rules data seeded from `docs/domain/malaysia-personal-finance.md`; `[S]`/`[P]` items marked **V** until verified against official PDF. | M `V` | 2 |
| FR-STAT-07 | Settings page lists loaded rule sets with source + review date; owner can update/add a year's table without code change (import CSV/JSON). | S | 2 |

### 2.5c Tax tracking (optional) — `FR-TAX`
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-TAX-01 | Tax-relief tracker: user tags receipts/transactions to relief categories per YA (category list loaded per YA from FR-STAT). **Never infer eligibility from merchant descriptions** (BR-TAX-04). | C | 5 |
| FR-TAX-02 | Zakat tracking (payroll + direct payments) with rebate-eligible flag; YTD zakat vs YTD PCB view. | C | 5 |
| FR-TAX-03 | Annual tax estimate (clearly **Estimate**) from YTD income, PCB, user-entered reliefs, rebates, zakat → projected refund/payable. | C | 5 |

### 2.5d Foreign currency — `FR-FX` (U v0.3 §10, OI-06 closed)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-FX-01 | Store per transaction: original currency, original amount, **settled MYR amount**, exchange rate (if stated), FX/foreign-transaction fee, transaction & posting dates. | M | 2 |
| FR-FX-02 | Ledger uses **settled MYR** from the statement; never an invented or market rate. Rate derived (MYR ÷ original) only for display, labelled "implied". | M | 2 |
| FR-FX-03 | FX fee recorded as separate fee expense when shown separately. | M | 2 |
| FR-FX-04 | Pending/unsettled foreign txn without MYR amount → not posted until settled. | M | 2 |
| FR-FX-05 | Multi-currency accounts/portfolios. | W | — |

### 2.6 Transaction relationship intelligence — `FR-MATCH` (Src 01 §2, U)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-MATCH-01 | Classify using relationships between transactions, not sign/merchant/description/column in isolation. | M | 3 |
| FR-MATCH-02 | Evidence considered: amounts, dates & posting delays, counterparty, reference, account ownership, history, partial amounts, recurrence, prior confirmations. | M | 3 |
| FR-MATCH-03 | Deterministic rules first; Claude suggests plausible relationships only. | M | 3 |
| FR-MATCH-04 | Match cardinalities: 1:1, 1:many, many:1, partial. | M | 3 |
| FR-MATCH-05 | Candidate types: owned-account transfer, card→eWallet reload, card repayment, pass-through, shared purchase reimbursements, refund↔purchase, EPP conversion↔original, salary advance↔adjustment. | M | 3 |
| FR-MATCH-06 | Each suggestion shows: linked txns, total in/out, unmatched difference, reason, descriptions, confidence/status, suggested treatment. | M | 3 |
| FR-MATCH-07 | Configurable matching windows and tolerances. | M | 3 |
| FR-MATCH-08 | Never force a match on equal amounts alone. | M | 3 |
| FR-MATCH-09 | Review actions: confirm, reject, mark income/expense/transfer/reimbursement/pass-through, split, link multiple. | M | 3 |
| FR-MATCH-10 | Confirmed relationships persisted and used consistently in all reports. | M | 3 |
| FR-MATCH-11 | "Unmatched Money Review" screen. | M | 3 |

### 2.7 Pass-through / staging funds — `FR-PASS` (Src 01 §2.1, U: "father … legal fees")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-PASS-01 | Dedicated Pass-Through Funds type. | M | 3 |
| FR-PASS-02 | Separate natures: third-party funds held, earmarked personal gift, reimbursable advance, personal income, loan. User confirms nature. | M | 3 |
| FR-PASS-09 | **Partial classification:** any amount ≤ the unresolved balance can be classified; the remainder stays unresolved; no duplicate cash; fund and offset balances reconcile after every step (CR-008). | M | 1 |
| FR-PASS-10 | **Spending before classifying:** outflows from unresolved money attach to the unresolved item; classification reclassifies the whole item history (on-behalf vs my expense). | M | 1 |
| FR-PASS-11 | **Suspense reporting** (CR-008): suspense shown in its own balance-sheet section, never as income or liability; net worth = assets − liabilities, provisional while unresolved (9100) or awaiting allocation (9200) ≠ 0; range = [NW − unresolved, NW + awaiting allocation]. | M | 1 |
| FR-PASS-08 | **Distinct accounting concepts** (BR-EAR-01..04): **third-party funds held** = liability (not your money; excluded from net worth and spendable); **personally owned earmarked funds** = your asset, earmarked sub-ledger (in net worth, excluded from spendable); **unresolved incoming** = cash stays in the real bank asset; offset in `Suspense:Unresolved-Ownership` (not income, not a liability); excluded from spendable cash; net worth shown as **provisional** with the unresolved amount stated (BR-EAR-03). Both earmark types reduce spendable cash but never share an account or report line. | M | 3 |
| FR-PASS-03 | Detect even when in ≠ out (RM3,000 in, RM2,800 out → RM200 remains earmarked / pending confirmation, **not** income). | M | 3 |
| FR-PASS-04 | Net personal income/spending impact 0 when fully passed through. | M | 3 |
| FR-PASS-05 | Sponsored expense stays visible as house-related txn; funding source recorded separately; not erased from ledger. | M | 3 |
| FR-PASS-06 | Report gross payments vs personally funded expenditure. | M | 3 |
| FR-PASS-07 | **Default for unspent remainder (OI-05 closed):** remainder (e.g. RM200 of RM3,000) stays in its classified bucket (third-party held, or owned-earmarked), or with ownership **unresolved** (cash still in bank, offset in suspense) if the nature was never confirmed — excluded from spendable cash, shown as *unresolved / reserved*. User resolves: **return** to sender, **retain for intended purpose**, or **reclassify** (gift → personal, loan → liability, etc.). Never auto-becomes income. | M | 3 |

### 2.8 Shared purchases & reimbursements — `FR-SHARE` (Src 01 §2.2, U: "colleague … zus")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-SHARE-01 | Split purchase into personal + third-party portions. | M | 3 |
| FR-SHARE-02 | ZUS RM60 card, RM48 repaid → gross 60, reimbursed 48, net personal 12; card liability stays 60 until card paid. | M | 3 |
| FR-SHARE-03 | Support full, partial, delayed, many→one, one→many, varying amounts, cross-account/eWallet, manual cash reimbursements, unpaid. | M | 3 |
| FR-SHARE-04 | Reimbursements never counted as salary/income. | M | 3 |
| FR-SHARE-05 | Track outstanding reimbursement receivables ("RM18 still awaiting"). | M | 3 |
| FR-SHARE-06 | **(OI-04 closed)** Reimbursement increases available bank cash but is **not** automatically reserved for card repayment. Track separately: reimbursement received · available cash · cash explicitly reserved for card repayment · total card outstanding · unfunded credit exposure. | M | 4 |
| FR-SHARE-08 | Each person's share is a separate portion; paybacks settle portions individually, partially and across several receipts; one receipt may settle several portions; outstanding per person and per purchase (CR-006). | M | 1 |
| FR-SHARE-07 | Optional, configurable **allocation rules** (e.g. "reserve reimbursements for the card that paid the original purchase"); default **off**; rule applications visible and reversible. | S | 4 |

### 2.9 Credit card & float intelligence — `FR-CC` (Src 01 §4, 05 §8, U)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-CC-01 | **Card → TNG RM200: eWallet asset +200, card liability +200, expense 0** (barring fees). TNG spend RM8 → expense 8. | M | 1 |
| FR-CC-02 | Bank → card repayment: asset −, liability −, no new expense. | M | 1 |
| FR-CC-03 | Per card: bank, nickname, masked no., limit, statement date/cycle, statement balance, due date, minimum, current outstanding, pending (if known), payments, available credit, instalments, interest, fees. | M | 4 |
| FR-CC-04 | Distinguish statement balance vs current outstanding. Different cycles per card. | M | 4 |
| FR-CC-05 | Full, partial, revolving, minimum payments. | M | 4 |
| FR-CC-06 | Utilisation per card and total. | M | 4 |
| FR-CC-07 | Credit Float Analysis: outstanding card spending, cash reserved for repayment, **unfunded card exposure**, % backed by cash, % of next salary needed, float trend over time. | M | 4 |
| FR-CC-08 | Never infer health from full statement payment alone. | M | 4 |
| FR-CC-09 | Minimum-only scenarios must show likely interest consequences. | M | 5 |
| FR-CC-10 | **Minimum repayment (BNM PD para 13.1):** the **verified issuer statement minimum** is authoritative. Any estimate = ≥5% of total outstanding **+ contracted monthly EPP and BTP instalments + ABC term-loan instalment**, per issuer profile, no double counting of billed instalments; labelled Estimate. **Never a universal 5%-only formula** (BR-CC-05). | M | 4 |
| FR-CC-13 | **Forecast fields kept distinct** (BR-CC-08): *actual amount payable* (verified statement balance/minimum) · *estimated statutory minimum* (no statement yet; labelled Estimate) · *planned payment*. Estimate never overwrites actual; replaced on statement import with variance kept. | M | 4 |
| FR-CC-14 | **Instalments counted once** (BR-CC-09): dedup key (plan, instalment no., cycle); billed instalments live inside the card payable and are never added again in debt calendar, cash-flow forecast or commitments totals; only unbilled future instalments appear in estimates. | M | 4 |
| FR-CC-15 | **Manual card statement tracking (CR-001, Ph 1):** per cycle statement date, due date, previous balance, statement balance, minimum payment, optional statement components; full cycle history with revisions; bank-reported current outstanding as a dated reported figure. | M | 1 |
| FR-CC-16 | **Payment allocation to cycles (CR-001):** repayments allocated to statement cycles (default oldest open cycle, minimum first; user override recorded); payments made, remaining payment due and remaining minimum derived per cycle; unallocated payments shown as credit towards the next statement. | M | 1 |
| FR-CC-17 | Strict separation shown and stored: bank-reported figures · Finsight ledger balance · user-planned payments · (Ph 4) estimated minimum. Billed instalments never added on top of the card payable (BR-CC-09). | M | 1 |
| FR-CC-11 | Card rules from the PD stored as effective-dated rule data (FR-STAT): grace ≥4 days, tier definitions, finance-charge caps, interest-free ≥20 days, late charge min(1%, RM100) floor ≤RM10, payment allocation order. Used for validation warnings and forecasts; the statement's actual figures always win. | M | 4 |
| FR-CC-12 | Automatic Balance Conversion (ABC) recognised: balance → 3-yr term loan within card limit; liability moves, no expense; instalment included in minimum. | S | 4 |

### 2.10 Instalments (EPP / IPP / BT) — `FR-INST` (Src 01 §5)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-INST-01 | Support EPP, IPP, card conversions, balance transfer, cash instalment plans. | M | 4 |
| FR-INST-02 | **RM2,400 → 12×RM200 EPP: purchase recognised once**; conversion linked; principal reduces; interest/fees separate; no double count card vs instalment liability. | M | 4 |
| FR-INST-03 | Distinguish billed instalment, unbilled principal, total remaining, card statement liability, limit utilisation; never sum overlaps. Support issuer-specific treatments. | M | 4 |
| FR-INST-04 | Per-plan view: bank, card, merchant, principal, conversion date, tenure, monthly, rate, fees, total cost, paid, remaining, outstanding, next date, completion date. | M | 4 |
| FR-INST-05 | Auto-detect plans from statements; user confirms uncertain terms. | M | 4 |

### 2.11 Loans & financing — `FR-LOAN` (Src 02, U: "housing loans, ASBF")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-LOAN-01 | Unified liability model + provider extensions; separate contracts, plans, schedules, actual payments, balances, accruals, linked assets, related card txns. | M | 4 |
| FR-LOAN-02 | Types: housing (conventional + Islamic), ASBF, personal, car hire purchase, education (incl. **PTPTN**), other secured/unsecured; employer advances (incl. payroll-deducted), family/personal loans. | M | 4 |
| FR-LOAN-03 | Loans & Financing dashboard: total outstanding, monthly servicing, principal, est. future interest/profit, due 7d/30d, overdue, maturities, secured vs unsecured, bank vs non-bank, short vs long term, breakdown by type. | M | 4 |
| FR-LOAN-04 | **Housing:** price, loan amount, outstanding, rate & changes, benchmark-linked, tenure/remaining, instalment, due date, lock-in, early settlement, extra principal, flexi/redraw. | M | 4 |
| FR-LOAN-05 | **Progressive disbursement:** approved vs disbursed vs undisbursed; progressive interest before full instalment. | M | 4 |
| FR-LOAN-06 | Instalment → principal (liability) + interest/profit (expense) + fees; not consumption. | M | 4 |
| FR-LOAN-07 | Property value as separate asset (labelled estimate); equity = value − secured debt; never spendable cash. | M | 4 |
| FR-LOAN-08 | **ASBF:** institution, amount, outstanding, tenure, instalment, rate & revisions, units financed/held, investment value, distributions, reinvestments, takaful, settlement terms. | M | 4 |
| FR-LOAN-09 | ASBF net equity = ASB value − financing; reinvested distributions ≠ cash; instalment ≠ investment expense. Projections only with stated assumptions. | M | 4 |
| FR-LOAN-10 | **Non-bank (SLoan etc.):** principal, disbursement date, cash received, upfront deductions, fees, net proceeds, rate, effective cost, tenure, schedule, outstanding, accrued, late fees, early settlement, total obligation. | M | 4 |
| FR-LOAN-11 | Loan proceeds ≠ earned income. | M | 4 |
| FR-LOAN-12 | Refinancing, early repayment, restructuring, settlement. | S | 4 |
| FR-LOAN-13 | **Islamic financing:** store contract type (BBA, Murabahah, Tawarruq, Musharakah Mutanaqisah, Ujrah, other) and track separately (BR-ISL-01..04): **economic principal**, **contractual obligation**, **unearned profit**, **ibra'** (monthly and on settlement), **lender-reported settlement balance** (dated). Ledger liability = economic principal + accrued profit due and unpaid; contractual figures are memo; treatment varies by contract type — **no universal "liability = principal" assumption**. Gaps vs lender figures shown, never plugged. Conventional loans also store lender-reported balance. | M | 4 |
| FR-LOAN-14 | Floating rate as reference rate (SBR/BR) + spread, effective-dated; rate change updates schedule. | S | 4 |
| FR-LOAN-16 | **Unknown principal/interest split (CR-003):** a financing payment without an authoritative split posts to *payments awaiting allocation* (9200); the real cash outflow is recorded once; principal is **not** reduced and no financing cost is invented; the loan shows verified principal, payments waiting for split and a provisional remaining-balance range; 9200 is never an asset, investment or spendable cash; net worth is provisional. | M | 1 |
| FR-LOAN-17 | Later allocation (lender statement, schedule, contract) is a non-cash reclassification to principal / accrued interest-profit / fees; re-allocations allowed; the original cash posting is never changed. | M | 1 |
| FR-LOAN-18 | Loan figures kept distinct for conventional and Islamic financing: principal outstanding, accrued interest/profit due, payments awaiting allocation (ledger) · unbilled charges, contractual obligation/selling price, unearned profit, ibra', lender-reported outstanding, settlement quote (reported figures/memo); gaps shown, never plugged. | M | 1 (ledger + reported) / 4 (contract terms) |
| FR-LOAN-15 | Loan repayments deducted via payroll (e.g. salary advance, PTPTN, cooperative) link payslip deduction → liability repayment, not expense. | M | 4 |

### 2.12 BNPL — `FR-BNPL` (Src 02 §5, U: "TiktokPayLater, Shopee Pay Later and Atome")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-BNPL-01 | Providers: SPayLater, TikTok PayLater, Atome, Grab PayLater, others. No assumed APIs — manual, import, screenshot, export. | M | 4 |
| FR-BNPL-02 | Track per purchase: provider, merchant, date, amount, down payment, financed, count, schedule, paid/remaining, outstanding, fees, late fees, interest, payment source, status. | M | 4 |
| FR-BNPL-03 | Non-monthly schedules (fortnightly, irregular). | M | 4 |
| FR-BNPL-04 | Purchase recognised once; instalments = liability repayment; fees separate. | M | 4 |
| FR-BNPL-05 | **BNPL paid via credit card:** BNPL liability settled, card liability created, later bank payment settles card; no duplicate expense. | M | 4 |
| FR-BNPL-06 | Show cash timing vs liability settlement timing. | M | 5 |

### 2.13 Recurring bills & subscriptions — `FR-REC` (Src 01 §6, U)

> v0.6: detection, candidate review and lifecycle behaviour is now specified by **FR-COM** (§2.13a), which takes precedence where they overlap. FR-REC-03/04/06/07 stay in force as the record, calendar and summary requirements.
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-REC-01 | Detect: software, streaming, mobile, insurance, internet, utilities, housing, education, cloud, memberships, other. | M | 4 |
| FR-REC-02 | Varying amounts; same merchant ≠ automatically subscription. | M | 4 |
| FR-REC-03 | Track merchant, category, amount, frequency, account, next/last payment, renewal, start/end, status (active/paused/cancelled), price history. | M | 4 |
| FR-REC-04 | Monthly/quarterly/annual; annual shown as monthly-equivalent for planning but actual date for cash flow. | M | 4 |
| FR-REC-05 | Distinguish subscriptions vs instalment principal vs loan repayments vs insurance vs variable utilities vs essentials. No double count with card statements. | M | 4 |
| FR-REC-06 | Recurring bills calendar + monthly commitment summary. | M | 4 |
| FR-REC-07 | Universal debt repayment calendar (all loans, cards, EPP, BNPL): daily/weekly/monthly totals, next salary, cash after payments, overdue, shortfalls; confirmed vs estimated vs minimum vs optional vs paid. | M | 4 |

### 2.13a Commitments & automatic commitment discovery — `FR-COM` (U G1 review Part C; CR-004/CR-005; design: `docs/design/commitments.md`)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-COM-01 | A **commitment** is a planning/contractual record, separate from ledger payments; linked, never merged. Discovering, confirming or editing commitments never creates postings (INV-10). | M | 1 |
| FR-COM-02 | Kinds: subscription, recurring bill, insurance/takaful, bank financing (housing, ASBF, personal, HP, PTPTN), non-bank financing (SLoan, employer advance, other), BNPL plan (SPayLater, TikTok PayLater, Atome, Grab PayLater, other), card instalment (EPP, IPP, BT, conversions, cash instalment, ABC), payroll deduction, other scheduled. | M | 1 (manual) / 3 (detected) |
| FR-COM-03 | **Manual commitments** (CR-005): create, edit, pause, complete, cancel; payment method & settlement path (direct cash, via card, via eWallet, via BNPL, payroll deduction); cadence; fixed/variable/schedule amounts; start/end; effective-dated versions; expected occurrences; manual linking of actual payments. | M | 1 |
| FR-COM-04 | Lifecycle: candidate → confirmed active → paused / completed / cancelled; candidates may be dismissed/ignored. Tracks provider, type, source account, payment method, start, frequency, expected amount or range, next due, original/remaining principal (when evidenced), total/remaining payments (when evidenced), fees, linked documents, linked transactions, last verification date, completeness. | M | 1 / 3 |
| FR-COM-05 | Distinguish: contractual obligations · subscriptions · recurring variable bills · instalment schedules · **repeated discretionary spending (habits)** · internal transfers/repayments (excluded). Repetition alone never proves an obligation. Separate reporting for habits and commitments. | M | 3 |
| FR-COM-06 | **Deterministic discovery engine** (no AI needed): merchant normalisation, exclusion of transfers/reloads/repayments, recurrence detection (weekly, fortnightly, monthly, quarterly, annual, variable monthly, multiple per month, contractually scheduled), amount profiles, versioned detection rules. | M | 3 |
| FR-COM-07 | **First-transaction detection:** instalment references ("1/3", "EPP 03/12", "ANSURAN"), provider tokens and biller codes create a candidate immediately. Evidence of a plan's existence, total principal, remaining instalments and future dates is tracked separately; unknowns listed as missing — **never invented**. | M | 3 |
| FR-COM-08 | Evidence quality strong/moderate/weak with the matching transactions shown; **candidates never auto-confirm**. | M | 3 |
| FR-COM-09 | New transactions are matched to existing (manual or confirmed) commitments **before** raising candidates — no duplicate commitments. Unique strong matches may auto-link (visible, reversible); ambiguous matches go to review. | M | 3 |
| FR-COM-10 | **Discovered Commitments review:** provider, type, matching transactions, frequency, typical amount, variability, first/last seen, estimated next, evidence quality, possible existing match, missing info; actions confirm, edit, merge, one-time purchase, spending habit, dismiss, ignore merchant/pattern, request review. Dismissed/ignored fingerprints are not re-raised. | M | 3 |
| FR-COM-11 | Generic marketplace merchants (e.g. Shopee) are not classified as SPayLater/SLoan or any financing without explicit provider tokens or document evidence. | M | 3 |
| FR-COM-12 | Identical or similar merchant names with different payment purposes (e.g. a Maybank card repayment vs a Maybank housing-loan payment; Shopee purchase vs SPayLater repayment) must not be matched to the same commitment. | M | 3 |
| FR-COM-13 | Claude may assist only with ambiguous merchant identity or financing relationships (AI on); outputs are low-weight evidence that never confirms or changes status. | S | 3 |
| FR-COM-14 | Price/amount changes detected → proposed new version (user confirms). | M | 3 |
| FR-COM-15 | Billing-date drift, unexpected extra charges and new financing arrangements detected → review items. | S | 3 |
| FR-COM-16 | Instalment completion detected (n = N) → proposed completion. | M | 3 |
| FR-COM-17 | Missed expected charges flagged only when statement coverage for that account and period is complete; otherwise "data gap". **Never auto-cancel** because of missing data. | M | 3 |
| FR-COM-18 | Payment reconciliation: one-to-one, many-to-one, one-to-many, partial payments, early settlement, late fees, refunds, card-funded instalments, account and provider changes. | M | 3 / 4 |
| FR-COM-19 | Contract schedules (loans, BNPL, EPP/IPP/BT/ABC) generate occurrences with contractual amounts and dates (Ph 4); evidence-only plans remain partial until documents/user confirm. | M | 4 |
| FR-COM-20 | **Cash-flow timing roles** for every planned/actual item: consumption date, liability creation, liability settlement, actual cash payment date. | M | 3 (actuals) / 5 (forecast) |
| FR-COM-21 | **No double counting:** via-card commitments produce no separate cash outflow (cash leaves via the card payable); occurrences inside a stated card cycle are not added again; BNPL via card moves liability without a second expense; payroll deductions reduce expected net salary; eWallet-paid items use the eWallet balance (reload = transfer). | M | 3 / 5 |
| FR-COM-22 | Separate totals: monthly expenditure · monthly debt service · monthly bank cash outflow · subscriptions · contractual repayments — each computed once from its own timing role. | M | 3 |
| FR-COM-23 | Upcoming payments list from confirmed commitments (due date, amount or range, how it's paid). | M | 1 |
| FR-COM-24 | Commitments & Subscriptions screen (monthly commitments, active subscriptions, upcoming bills, instalment schedules, recently discovered, increased amounts, needing verification, total monthly obligations, ending soon). | M | 1 (manual parts) / 3 |
| FR-COM-25 | Forecasts distinguish confirmed commitments, estimates and possible candidates; candidates excluded from totals by default and shown separately. | M | 5 |
| FR-COM-26 | Discovery runs after every import and on demand; every decision records the rule code/version and evidence (provenance to statement lines/documents from Ph 2). | M | 3 |

### 2.14 Cash flow & forecasting — `FR-CF` (Src 01 §7, 02 §8, 05 §10, U: "how much is my monthly cashflow")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-CF-01 | Calendar-month (**default**) and salary-to-salary periods; user selectable (see FR-PER). | M | 3 |
| FR-CF-02 | Actual cash flow: opening + salary + other income + reimbursements + pass-through in + other in − card payments − instalment/loan − bills/subs − cash purchases − pass-through out − other out = closing. | M | 3 |
| FR-CF-03 | Internal transfers cancel in consolidated view; bank→eWallet + eWallet purchase ≠ two outflows. | M | 3 |
| FR-CF-04 | Reconcile to actual opening/closing balances (fees, timing, adjustments). | M | 3 |
| FR-CF-05 | Reimbursements & pass-through shown separately. | M | 3 |
| FR-CF-06 | Personal economic view: earned income, personally funded spending, fixed commitments, financing costs, net generation/consumption, unreimbursed advances, change in unfunded card spending. Not labelled as bank cash flow. | M | 3 |
| FR-CF-07 | Forecast: salary, card statements, instalments, bills, subs, insurance, essentials, expected reimbursements, one-offs, other income. | M | 5 |
| FR-CF-08 | Daily projected balances + month-end projection. | M | 5 |
| FR-CF-09 | Confirmed vs estimated; scenarios with/without uncertain inflows; salary not guaranteed. | M | 5 |
| FR-CF-10 | Answers: will next salary be enough; remaining after commitments; safe-to-spend before payday; reduction needed to avoid credit next month; new credit required. | M | 5 |
| FR-CF-11 | Debt service across all liabilities; no double subtraction (BNPL via card). | M | 5 |
| FR-CF-12 | "Can I afford this?" — amount + payment method → impact. | M | 5 |
| FR-CF-13 | Scenarios: stop cards today, cut discretionary 20%, pay all in full, minimum only, extra to debt, cancel subs, delay purchase. | S | 5 |
| FR-CF-14 | Affordability and forecasts use **expected net cash salary**, never gross (FR-INC-17). | M | 5 |

### 2.15 Spending intelligence — `FR-SPEND` (Src 03 §1–3, U: "what did i spent a lot on, is it foods, shopping")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-SPEND-01 | Categories: food & dining, coffee, groceries, delivery, shopping, clothing, electronics, transport, petrol, toll, parking, public transport, entertainment, gaming, travel, personal care, healthcare, education, insurance, housing & utilities, subscriptions, gifts, family support, financing costs, misc. | M | 3 |
| FR-SPEND-02 | Subcategories (food: restaurants, fast food, coffee, delivery, convenience, groceries, workplace meals; shopping: essential, discretionary, clothing, electronics, household, gifts). Custom categories, merchant rules, corrections. | M | 3 |
| FR-SPEND-03 | Tag essential / discretionary / exceptional / reimbursable. Expensive ≠ unnecessary. | M | 3 |
| FR-SPEND-04 | Gross vs net personal spending (after reimbursements, sponsorship, pass-through, refunds, reversals; excl. card/BNPL/loan principal repayments, owned transfers). | M | 3 |
| FR-SPEND-05 | Merchant name normalisation; merchant rankings. | M | 3 |
| FR-SPEND-06 | Behaviour detection: high categories, rising trends, frequent small purchases, repeat merchants, weekday/weekend, salary-week spikes, end-of-month, subscription creep, shopping frequency, one-offs, post-raise changes, card-linked patterns. | S | 5 |
| FR-SPEND-07 | Monthly breakdown by category/merchant + month-vs-month comparison (Ph 3); daily/weekly/quarterly/yearly comparisons (Ph 5); equivalent periods, not misleading partial months. | M | 3 / 5 |
| FR-SPEND-08 | No causation from correlation; no inference of emotion/compulsion/motivation. | M | 3 |
| FR-SPEND-10 | **Gross vs personal spending (CR-006):** each purchase event keeps gross merchant amount, merchant, original payment instrument and portions (personal, reimbursable per person, on behalf, gift-funded). Reports provide gross merchant spending, personal spending, reimbursable, reimbursed and outstanding. Gross merchant spending is never derived from expense postings. | M | 1 (capture) / 3 (reports) |
| FR-SPEND-09 | **Basic monthly spending dashboard** (Ph 3): gross vs net personal spending, top categories, top merchants, essential vs discretionary, card-funded share. | M | 3 |

### 2.16 Budgets, savings & resilience — `FR-BUD` / `FR-SAV` (Src 03 §6–7)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-BUD-01 | Monthly category, weekly, salary-cycle, essential/discretionary, merchant budgets; savings targets; sinking funds; planned one-offs. | S | 5 |
| FR-BUD-02 | Suggested initial budgets from history; user confirms; no arbitrary ratios. | S | 5 |
| FR-BUD-03 | Show allocated, spent, remaining, projected month-end, overspend alerts, history. | S | 5 |
| FR-BUD-04 | Card/BNPL purchases consume budget at purchase, not again at repayment. | M | 5 |
| FR-SAV-01 | Track cash savings, emergency fund, sinking funds, goals, contributions, withdrawals, progress, consistency, buffers. | S | 5 |
| FR-SAV-02 | Savings transfers ≠ spending. | M | 3 |
| FR-SAV-03 | Property equity / financed ASB ≠ emergency cash. | M | 5 |

### 2.17 Financial health metrics — `FR-HEALTH` (Src 05 §11, 02 §9, 03)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-HEALTH-01 | Metrics: liquid net position, spendable cash after reserves, credit float coverage, unfunded card exposure, salary commitment ratio, utilisation, income vs expenses, monthly surplus/deficit, emergency runway, total liabilities, recurring commitments, MoM change, net worth, debt service ratio — **two labelled variants: BNM-style (÷ net income after tax & statutory deductions) and AKPK guide (÷ gross, reference ≤40%)**, neither called an official bank DSR (BR-DSR-01), short-term debt pressure (30d), credit+BNPL dependency (excl. mortgage/ASBF). | M | 5 |
| FR-HEALTH-02 | Tracked historically. | M | 5 |
| FR-HEALTH-03 | Debt reduction progress; card debt falling while SLoan/BNPL rises ≠ improvement. | M | 5 |
| FR-HEALTH-04 | No arbitrary scores; transparent calculation for every metric. | M | 5 |
| FR-HEALTH-05 | Stale/estimated asset valuations labelled. | M | 5 |

### 2.18 Data completeness — `FR-DATA` (Src 05 §14)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-DATA-01 | Know per account: latest statement, missing periods, balance confirmed?, pending review, reconciliation status, forecast staleness. | M | 2 |
| FR-DATA-02 | Freshness indicators ("Maybank current to 25 Oct, UOB not since Sept"). | M | 2 |
| FR-DATA-03 | Incomplete data never shown as verified; no fake "improvement" from missing statement. | M | 2 |
| FR-DATA-04 | Every screen distinguishes verified vs estimated figures. | M | 2 |
| FR-DATA-05 | Export all financial data (CSV/JSON) and import it back. Infra backups are owner's job. | S | 5 |

### 2.19 Dashboard & UI — `FR-UI` (Src 01 §8, 03 §8, 05 §12, U: "user friendly UI, great dashboard")
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-UI-01 | Premium modern fintech look: minimal, strong typography, whitespace, subtle transitions, clear hierarchy, readable charts. | M | 1+ |
| FR-UI-02 | Responsive desktop + mobile; light/dark themes. Optional PWA. | M / C (PWA) | 1 / 5 |
| FR-UI-03 | Approachable language; hide accounting jargon. | M | 1+ |
| FR-UI-04 | Overall situation understandable in ~30 seconds. | M | 5 |
| FR-UI-05 | Balanced dashboard — debt must not dominate. Areas: Money Overview, Where My Money Goes, Monthly Commitments, Credit & Debt, Financial Progress, Opportunities to Improve, AI Insights. | M | 5 |
| FR-UI-06 | Navigation: Dashboard, Transactions, Accounts, Credit Cards, Loans & Financing, BNPL, Instalments & Bills, Debt Calendar, Cash-Flow Forecast, Spending Analytics, Financial Health, Improve My Finances, AI Analyst, Statements & Imports, Unmatched Money Review, Settings. | M | phased |
| FR-UI-07 | Debt visuals distinguish secured, investment-linked, unsecured, cards, BNPL, conversions; not alarming; drill-down. | S | 4 |
| FR-UI-08 | Every number explainable — click through to underlying transactions. | M | all |

### 2.19a Reporting period & payday — `FR-PER` (U v0.3 §7, OI-03 closed)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-PER-01 | Default reporting period: **calendar month**. Alternative: **salary-to-salary** cycle. Switch any time. | M | 1 |
| FR-PER-02 | Payday configurable per income source in Settings; **if not configured, none is invented** (salary-cycle view disabled with prompt). | M | 1 |
| FR-PER-03 | Detect probable recurring salary date from verified deposits/payslips (e.g. "usually 25th–27th") and **suggest** for confirmation. | S | 3 |
| FR-PER-04 | Changing period preference re-computes reports only; **never alters ledger records**. | M | 1 |
| FR-PER-05 | Monthly, quarterly and annual reviews (extends FR-REV-01). | S | 5 |

### 2.19b Onboarding & out-of-the-box experience — `FR-ONB` (U v0.3 §12)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-ONB-01 | First-run guided setup after password configured; every step skippable; resume later. | M | 1 |
| FR-ONB-02 | Steps (progressive): bank & eWallet accounts → credit cards → salary (manual) or upload payslip → housing loan / ASBF → BNPL & personal loans → recurring bills → subscriptions → savings goals → import statements → review extracted transactions → first dashboard. Steps for not-yet-built modules hidden until their phase ships. | M | 1→5 |
| FR-ONB-03 | App usable with **minimal data** (e.g. one account + manual entries); no step mandatory. | M | 1 |
| FR-ONB-04 | Sensible defaults: MYR, en-MY, calendar month, Malaysian category set (FR-SPEND-01), common institutions pre-listed (Maybank, CIMB, Public Bank, RHB, Hong Leong, AmBank, UOB, Alliance, Bank Islam, BSN, TNG, ShopeePay, GrabPay, Boost; BNPL providers). | M | 1 |
| FR-ONB-05 | **Data completeness indicators** everywhere (extends FR-DATA): what's missing, why it matters, one-click to fix (e.g. "Add your UOB card to see full credit dependence"). | M | 2 |
| FR-ONB-06 | Setup checklist/progress widget on dashboard until dismissed. | S | 1 |

### 2.19c Branding — `FR-BRAND` (U v0.3 §1)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-BRAND-01 | Name **Finsight** everywhere (UI, titles, docs, CLI `finsight`). | M | 1 |
| FR-BRAND-02 | Official logo from `docs/brand/finsight-logo.png`; aspect ratio preserved; never stretched/recoloured beyond defined variants. | M | 1 |
| FR-BRAND-03 | Variants derived: header wordmark, login-screen lockup, **favicon / app icon from the "g" chart mark** (or "F" + bars), dark-mode variant ("Fin" in light ink). Produced as SVG where possible. | M | 1 |
| FR-BRAND-04 | Design tokens from logo: ink `#1A2024`, primary green `#168663` → `#0E7053`; charts/semantic colours harmonised with brand, accessible contrast both themes. | M | 1 |

### 2.20 AI analyst, coach & insights — `FR-AI` (Src 01 §9, 03 §3–5,9, 05 §13, 02 §10)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-AI-01 | Claude used for intelligence: relationship suggestions, merchant classification, recurring/instalment detection, anomaly explanation, NL Q&A, insights; plus extraction **fallback only** (T3: unknown layouts, hard OCR). Every AI feature degrades gracefully when AI disabled. | M | 2–5 |
| FR-AI-02 | "Ask Your Money" analyst answers from **backend-computed verified figures**; Claude never does arithmetic on raw text. | M | 5 |
| FR-AI-03 | Answers reference records; separate facts / projections / assumptions / suggestions. | M | 5 |
| FR-AI-04 | Read-only: cannot modify ledger, delete, or initiate payments. | M | 5 |
| FR-AI-05 | Must not: invent txns/balances/dates/terms, silently change balances, auto-confirm matches, post uncertain entries, treat reimbursements/pass-through as income, double count instalments. Missing data → say what's missing. | M | all |
| FR-AI-06 | Insights computed by deterministic engine; Claude only explains; each links to supporting txns. | M | 5 |
| FR-AI-07 | "Improve My Finances": personalised, realistic, specific, quantified, non-judgmental, prioritised recommendations; no generic "spend less"; don't assume subscription unused — ask. | M | 5 |
| FR-AI-08 | Improvement simulator (food −10%, shopping −RM200, coffee cap, cancel sub, fewer deliveries, no new BNPL, no card for discretionary, more savings, debt allocation, cash buffer) → impact on cash flow, savings, credit dependence, payoff timeline, emergency fund. Deterministic, assumptions documented. | S | 5 |
| FR-AI-09 | Coach mode: supportive, evidence-based, not patronising; respects disposable income, essentials, commitments. | S | 5 |
| FR-AI-10 | Debt Q&A across portfolio (owe total, next month, % salary to debt, costliest loan, BNPL active, "replacing card debt with BNPL?", early settlement saving). | M | 5 |

### 2.21 Monthly review & alerts — `FR-REV` / `FR-ALERT` (Src 03 §10–11)
| ID | Requirement | P | Ph |
|---|---|---|---|
| FR-REV-01 | Auto monthly review after statements reconciled: summary, spending, commitments, progress, 3–5 recommendations (reason, data, action, monthly/annual benefit, confidence, assumptions). | S | 5 |
| FR-REV-02 | No "improved" claim if data incomplete. | M | 5 |
| FR-ALERT-01 | Configurable alerts: budget limits, spikes, subscriptions, large bills, low projected cash, post-payday spending, float growth, new BNPL, missed savings. | S | 5 |
| FR-ALERT-02 | Thresholds configurable; disable per type; not excessive; no shaming language. | S | 5 |
| FR-ALERT-03 | Delivery channel: in-app. (Email/push not specified.) | S | 5 | 

---

## 3. Non-functional requirements

### 3.1 Security baseline — `NFR-SEC` (lightweight but adequate application baseline; no hardening programme, no deployment requirements)
| ID | Requirement | P |
|---|---|---|
| NFR-SEC-01 | Framework-level safety: parameterised queries (ORM), output escaping, no unauthenticated routes. | M |
| NFR-SEC-02 | Secrets (Claude API key, session secret, password hash) via env/server config only; never in git or browser. | M |
| NFR-SEC-03 | Logs never contain full account numbers, passwords, API keys or statement contents. | M |
| NFR-SEC-04 | Uploads: type/size/magic-byte check, stored outside web root, never executed. | M |
| NFR-SEC-07 | **Protected document access:** source documents served only through an authenticated endpoint (no static/public URL, no directory listing); opaque random IDs; `Content-Disposition` + correct content type; `Cache-Control: no-store`; same applies to thumbnails/derived images. | M |
| NFR-SEC-08 | Minimal security headers: CSP (self + required CDNs), `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, frame-ancestors none. | S |
| ~~NFR-SEC-05~~ | ~~Encryption at rest of documents/backups~~ — owner's disk/infra choice. | W |
| ~~NFR-SEC-06~~ | ~~Threat model, OWASP ASVS, DAST, pen-test~~ | W |

### 3.2 AI usage & cost — `NFR-AI` (Src 05 §15, 01 §9)
| ID | Requirement | P |
|---|---|---|
| NFR-AI-01 | Global AI on/off switch in settings; app fully usable with AI off (manual + parser paths). | M |
| NFR-AI-02 | Configurable model per task (default Sonnet for extraction fallback & analysis; Haiku for cheap classification). | M |
| NFR-AI-03 | Token usage + cost tracking per call and per statement; monthly spend cap; retry limits. | M |
| NFR-AI-04 | Cache AI results by document hash; never re-send a duplicate document. | M |
| NFR-AI-05 | Delete uploaded source documents on demand. | S |
| ~~NFR-PRIV-*~~ | ~~Per-upload consent prompts, redaction, PDPA alignment, retention policies~~ — owner accepts Claude processing. | W |

### 3.3 Reliability & data integrity — `NFR-REL`
| ID | Requirement | P |
|---|---|---|
| NFR-REL-01 | Every journal entry balances (DB-level constraint + tests). | M |
| NFR-REL-02 | Imports idempotent; concurrent imports safe. | M |
| NFR-REL-03 | Schema migrations (Alembic) with tests; health-check endpoint. | M |
| ~~NFR-REL-04~~ | ~~Backup RPO / restore drills~~ — owner's infra. | W |

### 3.3a Local runtime & packaging — `NFR-DEP` (development/UAT only; deployment is not a product requirement)
| ID | Requirement | P |
|---|---|---|
| NFR-DEP-01 | One command starts the full stack locally for dev/UAT (Docker Compose: web, api, worker, Postgres). | M |
| NFR-DEP-02 | All config via env vars / one `.env`; no host-specific paths (keeps future deployment the owner's free choice). | M |
| NFR-DEP-04 | Data (DB + uploads) in clearly separated volumes/directories. | M |
| NFR-DEP-05 | Deployment scripts, TLS, infra, Cloudflare Workers compatibility = not required. | W |

### 3.4 Usability & accessibility — `NFR-UX`
| ID | Requirement | P |
|---|---|---|
| NFR-UX-01 | Readable colour contrast; readable charts in light & dark. | M |
| NFR-UX-02 `A` | Keyboard-usable core flows (formal WCAG audit not required). | C |
| NFR-UX-03 `A` | Supported browsers: latest Chrome, Safari (incl. iOS). | S |

### 3.5 Performance — `NFR-PERF` (`A` — not in sources)
| ID | Requirement | P |
|---|---|---|
| NFR-PERF-01 `A` | Dashboard loads < 2s with 3 years of data (~20k txns) on modest hardware. | S |
| NFR-PERF-02 `A` | Statement processing async; UI shows progress/status. | M |

### 3.6 Maintainability & tech constraints — `NFR-TECH` (Src 01 §11, 05 §2)
| ID | Requirement | P |
|---|---|---|
| NFR-TECH-01 | Next.js + TypeScript + Tailwind + shadcn/ui + Lucide + Recharts. | M |
| NFR-TECH-02 | **Python + FastAPI** + SQLAlchemy + Alembic + PostgreSQL; background worker (OI-08 closed: chosen for Decimal correctness, PDF/OCR ecosystem, testability). Keep it simple: modular monolith, no microservices, no message broker beyond what the worker needs. | M |
| NFR-TECH-03 | Docker Compose (or Podman), persistent volumes. | M |
| NFR-TECH-04 | pdfplumber / PyMuPDF for text layer; OCRmyPDF + Tesseract (eng, msa) for local OCR; Claude only as T3 fallback. | M |
| NFR-TECH-05 | No mock data or placeholder calculations presented as complete. | M |
| NFR-TECH-06 | Modular, documented, testable: each domain module (ledger, import, income, matching, credit, loans, cashflow, spending, ai) has a README, public interface and its own tests. | M |

---

## 4. Mandatory acceptance scenarios (test catalogue)

Each becomes ≥1 automated test with synthetic Malaysian fixtures. `AT-` IDs are referenced in the traceability matrix.

**Extraction tiers (new in 0.2)**
AT-71 Digital Maybank PDF parsed by T1 with AI disabled, reconciles · AT-72 Scanned PDF → T2 OCR → parser reconciles · AT-73 Unknown layout → T3 Claude, validated, routed to review · AT-74 Parser fails reconciliation → never auto-posted; drift flagged; awaits user decision · AT-75 Cross-check mode diff shows planted mismatch · AT-76 Password-protected PDF decrypted locally · AT-77 CSV export import (T0) · AT-78 AI disabled → no outbound calls at all

**Password gate (new in 0.2)**
AT-79 Unauthenticated request to every route/file (incl. document endpoints) → denied · AT-80 `set-password` changes password & kills old sessions · AT-81 App refuses start with no password configured

**Income & payslip (new in 0.3)**
AT-82 Digital payslip parsed (T1) with AI off; payroll validation passes · AT-83 Scanned/JPEG payslip → OCR → validated · AT-84 Payslip where gross − deductions ≠ net → routed to review · AT-85 Employer EPF/SOCSO/EIS excluded from spendable income and cash · AT-86 Payslip + matching bank deposit → salary counted once · AT-87 Deposit differs from net (split across 2 accounts) → linked, difference zero · AT-88 Deposit differs from net (adjustment) → unlinked difference shown · AT-89 Month with manual income only · AT-90 Bonus month: separate line, not projected as recurring · AT-91 Payroll claim reimbursement ≠ earned income · AT-92 Salary-advance deduction reduces employee-advance liability · AT-93 Zakat via payroll recorded as zakat · AT-94 PCB never labelled final tax · AT-95 Two income sources, irregular freelance income · AT-96 Forecast uses net cash salary, not gross · AT-97 YTD continuity check

**Statutory rules (new in 0.3)**
AT-98 EPF cross-check uses Third Schedule band, not % · AT-99 SOCSO/EIS cross-check uses band table; wage above RM6,000 ceiling (from 2024-10-01) capped · AT-100 Pay period before a rule's effective date uses the older rule · AT-101 Missing rule set → estimate disabled, payslip value used · AT-102 Age ≥60 category switch

**FX, period, earmark, onboarding (new in 0.3)**
AT-103 Foreign card txn posted at settled MYR; FX fee separate · AT-104 Unsettled foreign txn not posted · AT-105 Switch calendar ↔ salary cycle: ledger unchanged, reports recompute · AT-106 No payday set → no invented cycle · AT-107 RM200 earmarked remainder excluded from spendable; resolve via return/retain/reclassify · AT-108 RM48 reimbursement raises cash but not "reserved for card" unless rule on · AT-109 Fresh install with one account → dashboard renders with completeness prompts · AT-110 Islamic financing statement with unearned profit → ledger liability = economic principal + accrued due; unearned profit memo only

**G0 review additions (new in 0.4)**
AT-111 Payslip with EPF tracking **off** → employee EPF posted to `Asset:Retirement:EPF`, not expense; excluded from liquid assets · AT-112 PCB posted as tax expense; net worth not increased by PCB; refund recognised only on assessment · AT-113 Card minimum = 5% + EPP instalment + BTP instalment (statement figure wins; estimate matches components) · AT-114 Minimum estimate never equals 5%-only when EPP/BTP active · AT-115 ABC conversion: liability moves to term loan within limit; instalment in minimum; no expense · AT-116 Late charge validation: min(1%, RM100), floor ≤RM10 · AT-117 Card statement where final balance reconciles but component subtotal (fees) doesn't → review (compensating error) · AT-118 Bank statement with broken running balance on one row → review · AT-119 Missing page detected although totals reconcile → review · AT-120 Payslip uploaded after provisional salary posting → non-cash reclassification journal, audit-linked to original, salary counted once, history not rewritten · AT-121 Known-layout drift with AI enabled → no Claude call until user approves that document · AT-122 SKBBK effective dating: payslip for June 2026 (mandatory for all) vs August 2026 (local voluntary / foreign mandatory) → correct participation status per date · AT-123 Islamic BBA statement: economic principal ≠ contractual obligation; settlement quotation gap shown, not plugged · AT-124 Third-party funds vs owned earmarked gift: both excluded from spendable, only owned counts in net worth; unresolved incoming stays in bank balance, excluded from spendable, net worth provisional · AT-125 CSRF: state-changing request without valid token → rejected · AT-126 Throttle: 6th failed login within window → locked out · AT-127 Document URL fetched without session / guessed ID → denied; response `no-store` · AT-128 Session cookie has `Secure`, `HttpOnly`, `SameSite`

**Final G0 clarifications (new in 0.5)**
AT-129 Payslip linked to an existing statement-reconciled salary deposit → exactly one bank cash line remains; correction journal has **zero** bank/cash lines; bank balance and statement reconciliation identical before/after; salary income counted once · AT-130 Unresolved RM3,000 receipt → bank balance includes it and statement reconciles; spendable cash excludes it; no liability created; net worth flagged provisional with RM3,000 unresolved; after classification as owned earmarked gift → net worth no longer provisional, bank line unchanged · AT-131 Statement without running balances or component subtotals but with opening/closing → passes; validation report marks those checks "not applicable" · AT-132 CSV export with no balances at all → not rejected; routed to user-confirmed review, labelled "unanchored" · AT-133 Local worker payslip after 8 Jul 2026 without SKBBK → no warning; estimates exclude SKBBK · AT-134 Local worker payslip with SKBBK → accepted, participation inferred opted_in · AT-135 Foreign worker payslip missing SKBBK → "check with HR" warning, payslip value posted · AT-136 Card forecast: cycle with imported statement uses statement minimum/balance as actual and does **not** add the billed EPP instalment again; next cycle (no statement) shows labelled estimate incl. scheduled EPP instalment once; on statement import the estimate is replaced and variance recorded

**G1 design review additions (new in 0.6)** — phase in brackets
*Commitment discovery:* AT-137 Three matching monthly subscription charges → exactly one candidate [3] · AT-138 Variable Maxis bill (RM88–RM132) → one recurring-bill candidate with range [3] · AT-139 Weekly ZUS purchases → spending-habit proposal, not a subscription [3] · AT-140 "ATOME INSTALMENT 1/3" → candidate from first transaction; N=3 evidenced; principal/remaining dates listed as missing, not invented [3] · AT-141 Shopee payment without provider token → no SLoan/SPayLater classification [3] · AT-142 Manual Netflix commitment + imported charge → linked, no duplicate candidate [3] · AT-143 RM55 → RM62 → price-increase review, new version on confirm [3] · AT-144 Missing statement month → occurrence "data gap", commitment stays active [3] · AT-145 Two payments settle one occurrence → paid [1 manual / 3] · AT-146 Partial payment → partially_paid with outstanding [1 manual / 3]
*Financial correctness:* AT-147 Netflix RM55 on AMEX → spending once at charge; cash out only via AMEX payment; forecast cash total excludes a separate RM55 [3 actual / 5 forecast] · AT-148 Atome instalment charged to AMEX → BNPL liability ↓, card ↑, no second expense [4] · AT-149 RM1,300 housing payment, split unknown → 9200; verified principal 265,000 unchanged; provisional remaining balance 263,700–265,000; 9200 excluded from assets/spendable; NW provisional [1] · AT-150 Later allocation 820/480 → principal ↓ 820; no new cash line; 9200 cleared [1] · AT-151 ZUS gross RM60 vs personal RM12; Ben paid 18, Chong 10 of 18 → outstanding 20 [1] · AT-152 RM3,000 unresolved → 2,500 held + 500 unresolved → bank 3,000 unchanged; F3 holds; NW range [0, 500] [1] · AT-153 Three payslips then official EPF 30,000 → only evidenced/confirmed items posted; contributions not duplicated; verified. Variant: no explanation given → nothing posted, unreconciled difference shown, EPF stays unverified [1] · AT-154 Reverse unverified manual cash entry allowed (balance changes, audited); plain reversal of statement-reconciled cash refused; controlled correction (reversal + corrected replacement in one group, re-reconciled) allowed; recategorise keeps cash [1; workflow Ph 2] · AT-155 Maybank card repayment vs Maybank housing-loan payment; Shopee purchase vs SPayLater repayment → not matched to the same commitment [3] · AT-156 Forecast shows confirmed / estimated / candidate separately; candidates excluded from totals [5]
*Coverage gaps closed:* AT-157 Cross-account transfer Maybank → CIMB: no spending, eliminated in consolidated cash flow [1/3] · AT-158 Credit float coverage & unfunded card exposure computed for a card-dependent month [4] · AT-159 Annual subscription: monthly-equivalent for planning, actual annual cash date in forecast [3/5] · AT-160 EPP instalment + Atome instalment in same month on same card → each counted once inside card payable [4] · AT-161 "TIKTOK PAYLATER" token → bnpl candidate [3] · AT-162 "SPAYLATER" token → bnpl candidate [3] · AT-163 SLoan disbursement (fees upfront) + instalments via Maybank → liability, 9200/allocation, commitment links [4] · AT-164 PTPTN payroll deduction commitment → reduces expected net salary, no separate cash out [4/5] · AT-165 Card repayments allocated to oldest open cycle; override recorded; remaining due per cycle [1] · AT-166 Paid law firm before classifying → classified held (spending 0) vs gift (spending 2,800) [1] · AT-167 Revised payslip same period → old breakdown reversed (non-cash), income counted once [1] · AT-168 Payroll advance recovery RM200 → employer-advance liability ↓, spending unchanged [1] · AT-169 Creating/confirming/editing commitments creates zero postings [1/3]

**Core / credit (Src 01 §10, 05 §16)**
AT-01 Card→TNG reload then eWallet spend (only RM8 expense) · AT-02 Bank→card repayment · AT-03 Father RM3,000 → RM3,000 law firm · AT-04 Father RM3,000 → RM2,800, RM200 earmarked · AT-05 ZUS RM60, RM48 from 3 colleagues · AT-06 Partial reimbursement w/ unpaid remainder · AT-07 Many reimbursements → one purchase · AT-08 One reimbursement → many purchases · AT-09 Unrelated equal amounts NOT matched · AT-10 RM2,400 → 12-mo EPP · AT-11 EPP with fees/interest · AT-12 Partial card repayment · AT-13 Full repayment while relying on new credit · AT-14 Annual subscription renewal · AT-15 Variable utility bill · AT-16 Missing/duplicated statements · AT-17 Refunds & reversals · AT-18 Reimbursement after reporting month · AT-19 Salary forecast w/ unpaid obligations · AT-20 Forecast w/ uncertain reimbursements · AT-21 Multiple cards, different cycles · AT-22 Interest & fees · AT-23 AI extraction failure · AT-24 Invalid structured output · AT-25 Concurrent imports · AT-26 Auth & session security · AT-27 Access control · AT-28 File upload security · AT-29 Statement arithmetic reconciliation · AT-30 Duplicate import idempotency

**Loans / BNPL (Src 02 §13)**
AT-31 Progressive housing disbursement · AT-32 Mortgage principal/interest split · AT-33 Housing rate change · AT-34 ASBF repayment + asset tracking · AT-35 ASB distribution reinvested · AT-36 SPayLater split · AT-37 TikTok PayLater schedule · AT-38 Atome initial payment + remainder · AT-39 BNPL instalment charged to card · AT-40 SLoan with upfront deductions · AT-41 SLoan principal/interest · AT-42 EPP of existing card purchase · AT-43 Duplicate liabilities card vs BNPL statements · AT-44 Early settlement fees/rebates · AT-45 Missed payment + late fee · AT-46 Multiple repayment dates in a month · AT-47 Debt reduction offset by new borrowing · AT-48 Salary can't cover repayments · AT-49 Loan statement incl. unearned future charges · AT-50 Missing loan statements / estimated balances

**Spending / wellness (Src 03 §13)**
AT-51 Gross vs net personal spending · AT-52 Shared restaurant + reimbursements · AT-53 Pass-through family funds in spending · AT-54 Food categorisation · AT-55 Shopping subcategory · AT-56 Subscription detection · AT-57 Refund-adjusted spending · AT-58 Card purchase vs repayment · AT-59 BNPL purchase vs instalments · AT-60 Budget consumption timing · AT-61 Monthly cash-flow reconciliation · AT-62 Savings transfers · AT-63 Partial-month comparisons · AT-64 Spending trend detection · AT-65 Recommendation savings maths · AT-66 Incomplete statement data · AT-67 Unusual one-off expense · AT-68 Merchant normalisation · AT-69 Reimbursement across periods · AT-70 Multi-month improvement comparison

**Global invariants (property-based, every build)**
INV-01 Every journal entry balances · INV-02 Imports idempotent · INV-03 No double-counted consumption · INV-04 No double-counted liabilities · INV-05 Every reported figure traceable to ledger entries · INV-06 Three perspectives reconcile · INV-07 **Salary counted once** across payslip + deposit + any correction · INV-08 No posted entry is ever updated or deleted (corrections only by reversal/reclassification) · INV-09a Classification-only journals contain no cash movements and leave every bank/eWallet balance unchanged · INV-09b Statement-reconciled cash postings are never reversed on their own; genuine import/match errors are repaired through the controlled correction workflow (unmatch/rematch, or reversal + corrected replacement in one audited correction group, re-reconciled to the statement) · INV-09c Reversing a genuinely wrong unverified/user-confirmed manual cash entry is a full audited mirror journal (balance changes; original kept; once only) · INV-10 Commitments/candidates/occurrences/links never create or alter postings · INV-11 Purchase event gross = Σ portions = payment-instrument amount · INV-12 Loan principal decreases only by an allocated principal amount.

---

## 5. Delivery phases (scope per phase)

| Phase | Scope | Key requirement groups |
|---|---|---|
| 0 | Requirements sign-off, architecture, accounting model, schema, test plan | this SRS, `SDLC.md` |
| 1 | Foundation: branding, password gate + security baseline, onboarding (basic), accounts, ledger (incl. event links, cash evidence, reported figures), manual transactions, **manual income** incl. breakdown/revisions/EPF reconciliation, reporting period, basic dashboard; **CR-001** manual card statement tracking & allocation; **CR-002** manual unresolved/held/earmarked money (incl. partial classification), shared purchases, reimbursements; **CR-003** loan payments awaiting allocation; **CR-005** manual commitments + upcoming payments; **CR-006** gross vs personal capture | FR-BRAND, FR-AUTH (incl. 05/06/11), FR-ONB-01/03/04/06, FR-ACC-01/05, FR-LED-01..08/10..12, FR-TXN-01/02/06, FR-CC-01/02/15/16/17, FR-INC-01/02/20..23, FR-PER-01/02/04, FR-PASS-01..11 (manual), FR-SHARE-01..05/08 (manual), FR-LOAN-16/17/18 (ledger+reported), FR-COM-01/03/04 (manual)/23/24 (manual), FR-SPEND-10 (capture), NFR-SEC, NFR-DEP |
| 2 | Upload & tiered extraction for **statements and payslips** (parsers → local OCR → Claude fallback with drift approval), strengthened reconciliation + completeness checks, payroll validation, EPF retirement posting, statutory rules engine, FX, review, data completeness | FR-IMP (incl. 08a–e, 22), FR-INC-03..15 (14 posting)/19, FR-STAT, FR-FX, FR-DATA-01..04, FR-ONB-05, NFR-AI |
| 3 | **Automatic** relationship matching (transfers, pass-through, reimbursements, duplicates, salary ↔ deposit linking, payday detection) **+ automatic commitment discovery, candidate review, habits, lifecycle monitors (CR-004)** + basic spending categorisation, monthly spending breakdown incl. gross vs personal, and actual cash-flow reporting with separate monthly totals | FR-MATCH, FR-PASS (automatic detection), FR-SHARE (automatic), FR-TXN-03..05, FR-INC-16/17, FR-PER-03, FR-COM-02/04..18/20..22/24/26, FR-SPEND-01..05/07(monthly)/08/09/10(reports), FR-CF-01..06, FR-SAV-02 |
| 4 | Credit float, BNM card rules & minimum repayment, ABC, reimbursement allocation rules, EPP/IPP, detailed loan agreements (incl. Islamic 5-figure model, PTPTN, HP), ASBF, BNPL, SLoan, **contractual repayment schedules → commitment occurrences**, advanced commitment reconciliation, debt calendar, EPF balance tracking | FR-CC, FR-SHARE-06/07, FR-INST, FR-LOAN, FR-BNPL, FR-REC, FR-COM-18/19, FR-INC-14 (tracking) |
| 5 | **Advanced** forecasting & scenarios (using commitment timing roles; confirmed vs estimated vs candidate, FR-COM-20/21/25), salary dashboard, behaviour insights, budgets, savings goals, health metrics, AI analyst/coach, simulations, monthly/quarterly/annual reviews, alerts, optional tax tracking, export, PWA | FR-CF-07..14, FR-INC-18, FR-SPEND-06/07(extended), FR-BUD, FR-SAV-01/03, FR-HEALTH, FR-AI, FR-REV, FR-ALERT, FR-PER-05, FR-TAX, FR-UI-04/05, FR-DATA-05 |

---

## 6. Definition of Done — product level (Src 05 §18)

User can: (0) complete a skippable onboarding and see a first dashboard with minimal data; (1) log in with the server-set password in a browser; (2) add Malaysian bank accounts & cards; (3) upload real statements after login; (4) extract them — locally by parser/OCR, Claude only as fallback; (5) review & correct; (6) reconcile transfers without double counting; (7) see accurate bank/eWallet/card balances; (8) know genuinely available money; (9) understand card float dependence; (10) track instalments & commitments; (11) forecast next-salary sufficiency; (12) see spending patterns & progress; (13) ask AI questions grounded in verified records; (14) use comfortably on desktop & mobile; (15) export all data; (16) see which figures are verified vs estimated; (17) enter salary manually or upload payslips (incl. late payslip correcting a provisional salary without rewriting history) and see gross, statutory deductions, employer contributions and take-home, with salary never double counted against bank deposits; (18) see foreign transactions at settled MYR.

---

## 7. Open issues register

### 7.1 Closed in 0.3
| ID | Decision |
|---|---|
| OI-01 | Self-hosted app + DB; Claude API allowed for intelligence and fallback extraction. |
| OI-02 | Hosting/deployment: **not a product requirement**; owner decides later. |
| OI-03 | Default calendar month; salary-cycle optional; payday configurable, never invented; detection suggests (FR-PER). |
| OI-04 | Reimbursement ≠ reserved for card by default; optional configurable allocation rules (FR-SHARE-06/07). |
| OI-05 | Earmarked remainder stays earmarked/unresolved, excluded from spendable; user returns/retains/reclassifies (FR-PASS-07). |
| OI-06 | Foreign currency supported at basic level; settled MYR is authoritative (FR-FX). |
| OI-08 | Python + FastAPI backend (NFR-TECH-02). |
| OI-10 | Name: **Finsight** (FR-BRAND). |
| OI-12 | Cloudflare Workers compatibility: **out of scope**. |
| OI-13 | PDF is primary; CSV where bank offers it; XLSX optional (FR-IMP-01/01a). |

### 7.2 Open — non-blocking
| ID | Item | Default until resolved |
|---|---|---|
| OI-07 | Redacted sample statements & payslips per bank/employer. **Parser validation dependency, does not block G0.** | Synthetic fixtures; bank marked "beta"/unsupported until its parser passes golden tests. |
| OI-09 | Alert channel. | In-app only. |
| OI-11 | Claude-added `A` items (NFR-UX-02/03, NFR-PERF-*). | Accepted as S/C, adjustable later. |
| OI-14 | Remaining unverified statutory/provider values: **KWSP Third Schedule (1 Oct 2025) table rows**, **PERKESO Act 800 (EIS) table**, **HASiL YA2026 resident rates**, EPF bonus-month tier rule, zakat s6A(3) wording, all BNPL/SLoan provider terms. *Verified in 0.4:* BNM credit card PD (19 Dec 2025, paras 4, 13–14, 17–18, 20, 21.20), PERKESO Act 4 table incl. SKBBK, Lindung 24 Jam phases & voluntary status (FAQ 13 Jul 2026), SOCSO/EIS ceiling. | Unverified rules not loaded / cross-checks disabled; payslip & statement values authoritative; YA2026 tax estimate disabled. |

### 7.3 Accounting questions — revised in 0.4 per G0 review (defaults proposed; G0 can pass by accepting them)
| ID | Question | Proposed default |
|---|---|---|
| AQ-01 | How to post a payslip? | **Gross earnings** → `Income:Salary:<component>` (basic, allowances, OT, bonus, commission, arrears; payroll claims → reimbursement, not income). **Employee EPF** → `Asset:Retirement:EPF` **always** (distinct retirement category; never an ordinary expense; untracked balance labelled "unverified", outside liquid assets). **SOCSO invalidity / SKBBK / EIS** → `Expense:Statutory-Social-Insurance` (separate sub-accounts). **PCB** → `Expense:Income-Tax:Withheld` (not an asset; refund → `Receivable:Tax-Refund` only when assessed/filed; balance due → `Liability:Income-Tax-Payable` when assessed). **Zakat** → `Expense:Zakat` (rebate flag). **Advance/loan recovery** → reduces `Liability:Employer-Advance` (or the specific loan). **Net pay** → `Receivable:Salary-Due`, cleared by linked bank deposit(s). **Employer contributions** → memo only, or (if EPF tracking on) non-cash `Income:Employer-Retirement-Contribution` → `Asset:Retirement:EPF`; excluded from every cash/spendable/affordability figure. Journal must balance: Σ debits (EPF asset + expenses + liability reductions + salary-due) = Σ credits (gross earnings). |
| AQ-02 | Salary deposit recorded before payslip is uploaded. | Deposit posts `Bank` ← `Income:Salary:Unverified-Net` (provisional, flagged) and is reconciled to the bank statement. On payslip upload: post a **non-cash reclassification journal** (BR-PAY-05) — Dr `Income:Salary:Unverified-Net` (net) + Dr employee EPF asset + Dr statutory/tax/zakat expenses + Dr liability reductions = Cr `Income:Salary:<components>` (gross) — under a correction ID referencing the original entry. **The original deposit entry and its bank line are never reversed, duplicated or removed**; bank balance and statement reconciliation unchanged (AT-129). Salary counted once (INV-07); history never edited (INV-08). If deposit ≠ net, difference stays visible (AT-88). |
| AQ-03 | Late-arriving corrections (refund/reimbursement after a month's review). | Ledger posts on actual date; reports always recompute from ledger; saved monthly reviews keep a snapshot and show "revised since" badge. No period locking. |
| AQ-04 | Statement vs ledger mismatch after user edits. | Never auto-plug; show difference; user may post an explicit, labelled "reconciliation adjustment" entry. |
| AQ-05 | Asset valuations (property, ASB, EPF). | Manual or document-sourced values only, dated, labelled stale after N days (default 365 property, 30 ASB/EPF). |
| AQ-06 | Default for incoming funds whose nature is unconfirmed (e.g. father's RM3,000 before user classifies). | Cash **remains in the real bank/eWallet account** and keeps reconciling to the statement; the credit side goes to `Suspense:Unresolved-Ownership` (clearing account — **not income, not an invented liability**). Excluded from **spendable cash**. Accounting reports show the suspense line; **net worth is shown as provisional** ("RM X, of which RM Y ownership unresolved"). On classification, an auditable reclassification moves suspense → income / funds-held liability / owned-earmarked asset / loan / reimbursement; bank line untouched. |

## 7.4 G0 review traceability (v0.4)
| Review item | Requirements / rules changed | Tests |
|---|---|---|
| 1 EPF & PCB posting | AQ-01, FR-INC-14, FR-INC-15, BR-EPF-03/05/06, BR-TAX-01a | AT-111, AT-112, AT-85, AT-94 |
| 2 Late payslip correction | AQ-02, INV-07, INV-08 | AT-120, AT-86 |
| 3 Reconciliation & completeness | FR-IMP-08a–e, FR-IMP-18 | AT-117, AT-118, AT-119, AT-29 |
| 4 Islamic financing | FR-LOAN-13, BR-ISL-01..04 | AT-110, AT-123, AT-49 |
| 5 Drift vs unknown layout | FR-IMP-04f, FR-IMP-04g, T3 row | AT-74, AT-121, AT-73 |
| 6 BNM minimum repayment | FR-CC-10, FR-CC-11, FR-CC-12, BR-CC-05..07 | AT-113, AT-114, AT-115, AT-116 |
| 7 Phase re-plan | §5 Phases 3/5; FR-CF-01..06, FR-SPEND-01..05/07/08/09 → Ph 3 | AT-51, AT-54, AT-58, AT-61 (now Ph 3 exit) |
| 8 Security baseline | FR-AUTH-05, FR-AUTH-06, FR-AUTH-11, NFR-SEC-07, NFR-SEC-08 | AT-79, AT-125, AT-126, AT-127, AT-128 |
| 9 ≥90% no-AI target | FR-IMP-22; SDLC §7.3 | eval harness KPI (G2 Ph 2+) |
| 10 Third-party vs owned earmark | FR-PASS-08, FR-PASS-07, AQ-06, BR-EAR-01..04 | AT-124, AT-107, AT-04 |
| 11 Statutory verification | FR-STAT-06, OI-14, domain §3/§5/§6, BR-SOC-03 | AT-122, AT-99, AT-101 |

## 7.5 Final G0 clarification traceability (v0.5)
| Item | Requirements / rules | Tests |
|---|---|---|
| 1 Unresolved funds | AQ-06, FR-PASS-08, FR-LED-04, BR-EAR-03, INV-09a | AT-130, AT-124 |
| 2 Payslip ↔ deposit | AQ-02, FR-INC-16, BR-PAY-05, INV-07/08/09 | AT-129, AT-120, AT-86 |
| 3 Conditional statement checks | FR-IMP-08a/b/c/f/g | AT-131, AT-132, AT-117..119 |
| 4 Lindung 24 Jam participation | FR-INC-05, FR-INC-11, FR-INC-20, BR-SOC-03/04 | AT-122, AT-133, AT-134, AT-135 |
| 5 Card forecast | FR-CC-10, FR-CC-13, FR-CC-14, BR-CC-05/08/09 | AT-136, AT-113, AT-114 |

## 7.6 G1 design-review traceability (v0.6)
| Review item | Resolution | Requirements | Tests |
|---|---|---|---|
| A CR-001 | approved → Ph 1 | FR-CC-15/16/17 | AT-165, P1-09/10 |
| A CR-002 | approved → Ph 1 | FR-PASS-01..11, FR-SHARE-01..05/08 (manual) | AT-03/04/05/07/08/107/124/130/151/152/166 |
| B2 suspense | formalised (accounting-model §3.1–3.4) | FR-PASS-09/10/11 | AT-130, AT-152, AT-166 |
| B3 loan split | CR-003 (9200 + allocation) | FR-LOAN-16/17/18, INV-12 | AT-149, AT-150 |
| B4 salary/EPF | EPF reconciliation, advances, revisions | FR-INC-21/22/23 | AT-153, AT-167, AT-168, AT-111 |
| B5 invariants | INV-09 split into a/b/c + cash evidence | FR-LED-11 | AT-154 |
| B6 gross vs net | CR-006 event portions | FR-SPEND-10, FR-SHARE-08, INV-11 | AT-151 |
| C commitments | CR-004 (Ph 3–5) + CR-005 (Ph 1 manual) | FR-COM-01..26, INV-10 | AT-137..148, AT-155, AT-156, AT-159..164, AT-169 |
| D schema/API | CR-007 event links, reported figures | FR-LED-10/12 | AT-150, AT-153 |
| E UX | plain-language glossary, commitments screen, three monthly totals | FR-COM-22/24 | E2E (test plan) |
| F phases | §5 updated | — | — |

## 8. Sign-off

| Role | Name | Decision | Date |
|---|---|---|---|
| Product owner (G0) | Owner (user) | ☑ **Approved** | 2026-10-31 |

**Recorded G0 decision (2026-10-31):** approved SRS v0.5, SDLC v0.4 and domain reference v0.3; **AQ-01 to AQ-06 accepted as written**; OI-07 and OI-14 acknowledged as non-blocking verification items. Next: Phase 1 detailed design (G1); no implementation before G1 approval.

G0 approval covers: SRS v0.5, `docs/SDLC.md` v0.4, `docs/domain/malaysia-personal-finance.md` v0.3 (with OI-14 verification pending), AQ-01..06 decisions.

## 9. Change register (change control after G0)

| CR | Title | Origin | Status | Affects |
|---|---|---|---|---|
| CR-001 | Manual credit card statement tracking, allocation and history in Phase 1 | Phase 1 design | **Approved 2026-10-31** | FR-CC-15/16/17; Ph 1 |
| CR-002 | Manual unresolved/held/earmarked money, splits, reimbursements in Phase 1 | Phase 1 design | **Approved 2026-10-31** | FR-PASS, FR-SHARE (manual); Ph 1 |
| CR-003 | Loan payments awaiting allocation (no false principal reduction) | G1 review B3 | **Approved 2026-10-31 (G1)** | FR-LOAN-16/17/18, INV-12; replaces the earlier "split pending → principal" default |
| CR-004 | Automatic commitment discovery | G1 review C | **Approved 2026-10-31 (G1)** | FR-COM-02/04..22/24..26; Ph 3–5 |
| CR-005 | Manual commitments + upcoming payments in Phase 1 | G1 review C9/F | **Approved 2026-10-31 (G1)** | FR-COM-01/03/04/23/24; Ph 1 |
| CR-006 | Gross vs personal spending event model | G1 review B6 | **Approved 2026-10-31 (G1)** | FR-SPEND-10, FR-SHARE-08, INV-11 |
| CR-007 | Event↔journal link table; reported figures | G1 review D | **Approved 2026-10-31 (G1)** | FR-LED-10/12 |
| CR-008 | Precise cash-evidence invariants; EPF reconciliation; formal suspense reporting; partial classification | G1 review B2/B4/B5 | **Approved 2026-10-31 (G1)** | FR-LED-11, FR-PASS-09..11, FR-INC-21..23, INV-09a/b/c |
| CR-009 | AI chat assistant that drafts setup (banks, cards, eWallets, loans, income sources, commitments, settings) **and manual transactions** from plain language; every draft is shown as a proposal and saved only on owner confirmation through the normal domain services; Claude never posts or computes balances; AI off = feature unavailable, zero calls | Owner request 2026-11-01 | **Approved 2026-11-02** (owner): build now as Phase 4.5, scope setup + manual transactions | New FR-CHAT (to be specified in the Phase 4.5 design note); NFR-AI-01..04 apply; Ph 4.5 |
| CR-010 | AI provider and reading options (owner 2026-11-09, RC1): (a) Anthropic-compatible endpoint via `FINSIGHT_AI_BASE_URL`; the key stays in the server `.env` only. (b) Settings: model discovery, chat/document model choice, connection test (fixed prompt, no financial data). (c) Consent and share logs name the real destination (endpoint · model). (d) Statement reading per upload, with a default in Settings: *on this machine* (default) / *AI only* (page images, no OCR) / *AI + OCR cross-check* (full local text of every page sent as helper data; AI rows vs local amounts compared; every disagreement fails review — FR-IMP-04d). Choosing AI at upload is that document's explicit consent. AI output is validated and reviewed exactly like a parser's. OpenAI-compatible endpoints deferred (backlog). | Owner | **Approved 2026-11-09 (owner instruction)** | FR-IMP-04c/04d/17, NFR-AI-01..04; amends "deterministic first" to "deterministic by default, AI when the owner chooses it per document" |

No previously approved behaviour is removed. The only behaviour **replaced** is the Phase 1 design default (never part of the approved SRS) that posted an unknown loan split to principal; it is withdrawn by CR-003.
