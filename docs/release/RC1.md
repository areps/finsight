# Finsight RC1 — release report

| | |
|---|---|
| Version | **1.0.0-rc.1** (`VERSION`; `/api/v1/health` reports `1.0.0rc1`) |
| Release | tag **`v1.0.0-rc1`**. Application code verified on **`2b8c070`**. The tag adds only the secrets-scanner fix (`6ddb5fb`) and this report and evidence. |
| Date | 2026-11-09 |
| Scope | Phases 1–5c, CR-009, CR-010. Phase 5d is frozen; FR-TAX-01..03 are owner-excluded. |
| Gates | G2: every phase conditionally approved or closed. **G3 (your hands-on acceptance) is not recorded for any of P3/4, 5a, 5b or 5c.** Use `docs/qa/rc1-acceptance-checklist.md`. |

## 1. Verification (on the release commit)

`make verify` on `2b8c070` (2026-11-09 13:58, the only verify run; nothing overlapping). Evidence: `docs/qa/evidence/rc1/`.

| Check | Result |
|---|---|
| Backend lint, type check, production build | PASS |
| Backend tests + Hypothesis properties | **PASS: 331 passed**. The 6 live-AI tests are skipped there by design and run separately (below). |
| Local OCR end to end, extraction accuracy (no AI) | PASS |
| Migrations up / down / up, worked examples S1–S8 | PASS |
| bandit, pip-audit, pnpm audit | PASS |
| Browser UAT (Playwright, isolated `finsight_uat` stack) | **PASS: 55/55** |
| Coverage (pytest + UAT combined) | PASS. Money modules **95%** (gate ≥95%); all backend 90%. |
| Secrets / real-data scan | **FAIL on `2b8c070`, PASS on `6ddb5fb`.** The failure was a false positive on provider response IDs in the live-AI evidence. Checking it showed the private-key pattern had **never** run, because grep read it as an option. Fixed; all 7 patterns proven with planted samples. |

Limitations:
- The UI for the new CR-010 controls (Settings AI card, upload reading choice) is checked by the type check, build and API tests, plus your checklist (B4a, F1). It has **no Playwright UAT** of its own.
- The live AI suite is not part of `make verify`, because it costs tokens and needs the key. Run it with `make live-ai-check`.

**Live AI** (`make live-ai-check`, evidence in `docs/qa/evidence/rc1/`):
- **Result: 6/6 passed.** 18 real responses from **rootsys.cloud · glm-5.3**, ≈8.1k tokens. Response IDs are recorded.
- **Setup:** synthetic data only, in the disposable database `finsight_livecheck`.

| Live test | What really happened |
|---|---|
| Consent, then a fact from Finsight's tools | With nothing shared, it asked for permission and sent no figures. With balances shared, it called `get_position` and cited `spendable_cash` (RM5,000.00). |
| PDF + Excel + image, follow-up, comparison | It read the statement closing balance (7,681.42), the spreadsheet value (7,500) and the receipt image (RM23.40). It compared the statement with the ledger. Its own subtraction (181.42) appeared only under its interpretation, never as a fact. |
| Revocation | After revoking, none of the disclosed figures or file names were in later requests. Earlier answers were withheld. |
| Attempted change | It refused. Journals, events and confirmations were unchanged, and no drafts were confirmed. |
| Errors | A timeout, a bad key (real 401) and the token cap were all handled. The cap refused before anything was sent. |
| Statement read by AI (AI only; AI + OCR) | Both read 10/10 rows. Every statement check passed. The cross-check found 0 disagreements. The statement was staged, never posted. |

**Defects the live test found, and fixes** (`f19520d`):
1. **Resend after revocation.** A follow-up answer repeated earlier figures without calling a tool, and was resent after revocation. Now every answer after a withdrawn disclosure is withheld, and a regression test covers it.
2. **Unshared source labelled as a record.** A source that wasn't shared was labelled "From your records". It now moves to Not checked.
3. **AI extraction output rejected by the schema.** Fixed by an inlined schema, ISO dates, error feedback on the retry, and reading the string "null" as unknown.

## 2. Security and data integrity

- **Access:**
  - One password gate covers every page, API route and document; an unauthenticated API call returns 401.
  - CSRF and login lockout are in place.
  - Every port binds to `127.0.0.1` only. **Not exposed to the network or the internet.**
- **AI:**
  - The key exists only in `.env`. That file is git-ignored with permissions 0600, and the key is never returned, logged or committed. Every evidence file is scanned for it.
  - Nothing is sent without consent. Each upload's reading choice is that document's consent.
  - The consent panel names the real destination.
- **Data safety (all demonstrated 2026-11-09):**
  - **Your live database:** "All ledger invariants hold". `make backup` passed its restore check: 75 tables with identical row counts, and the audit is clean.
  - **Isolated RC1 test stack** (Docker images, ports 3100/8100):
    - sign-in and data entry worked;
    - text and scanned imports worked in the container (T1 and T2 OCR);
    - data survived `restart` and `down`/`up`;
    - a backup was restored with `make restore` (the newer data was removed, both documents returned with the right permissions, and a safety backup was taken first).
  - **Migration:** your 2 Nov backup was upgraded 0201 → 0601 in a disposable database. Every row was kept and the audit was clean.
  - **Tests can't touch your data:** pytest, UAT and verify all refuse any database name that isn't clearly disposable (`finsight_*test*`, `finsight_*uat*`). Only one verify can run at a time.
- **To do yourself:** rotate the rootsys key. It was pasted in chat, and you said you'll rotate it once you start using RC1.

## 3. Start, stop, access

You run Finsight with the Docker stack. Before the first start, **stop the dev servers** you have running (`make api` / `make web` on :8000 and :3000), because they use the same ports.

```
make start     # first time builds the images (~5 min); then → http://localhost:3000
make status    # containers + health (shows the version)
make logs      # follow the logs
make stop      # stop; all data is kept
make password  # change your password (signs out every session)
```

- **Restarts:** the containers restart automatically if one stops unexpectedly. After a Mac reboot, run `make start` (Colima isn't started automatically).
- **Updating:** `git pull && make start`. Migrations run on start; take a `make backup` first.
- **Don't** use `docker compose down -v`. The `-v` deletes your data volumes.

## 4. Backup and restore

```
make backup                                         # → data/backups/finsight-<date>.dump + .uploads.tar + .sha256
make restore FILE=data/backups/finsight-<date>.dump # asks you to type the name; backs up the current data first
```

- `make backup` proves itself every time: it restores the backup into a throwaway database, compares row counts and runs the ledger audit.
- Backups contain your financial data and the password hash. Keep `data/backups/` private and copy it somewhere safe. That folder is git-ignored.

## 5. What's ready, disabled, deferred

| Ready in RC1 | Notes |
|---|---|
| Sign-in; accounts, cards, eWallets, loans, BNPL | |
| Statement import: CSV, PDF (including password-protected) and scans (local OCR); review, reconcile, post; dedupe | Real bank parsers stay **unverified** (`supported=False`) until you check their rows (checklist B2). |
| **Reading with AI** (CR-010): AI only, or AI + full-OCR cross-check | Up to 20 pages. The result is always validated and reviewed before posting. |
| Balances, spending, cash flow, card bills and minimums, instalments, debt calendar | |
| 60-day forecast, safe-to-spend, affordability | |
| Budgets, savings goals, alerts, reviews, what-if | |
| **Ask your money** with documents (PDF, Excel, images); assistant drafts (CR-009) | Live-verified on rootsys.cloud / glm-5.3. |
| Settings: AI endpoint, **model discovery**, model choice, connection test | |

| Not in RC1 | Status |
|---|---|
| Anthropic's own API (api.anthropic.com / Claude models) | Supported by configuration, but **not live-tested**: your endpoint serves GLM/DeepSeek/Kimi, not Claude. C-45-1 is closed for the custom endpoint only. |
| OpenAI-compatible endpoints | Deferred (backlog). Needs a translation layer for tool calls. |
| Phase 5d: as-of view, export/restore UI | Frozen (backlog). Use `make backup` / `make restore`. |
| Tax relief, zakat module, annual tax estimate | Owner-excluded. Payslip PCB, zakat and statutory deductions are unchanged. |
| Tracked limits | C-34-1..8 and C-34-10 (e.g. many-to-one matching, refinancing schedules); 5b limits (weekly and merchant budgets). See `docs/qa/phase-3-4-g2-package.md` and `docs/qa/phase-5b-report.md`. |

## 6. Known limits (not blocking)

- **Data privacy:** rootsys.cloud is a third-party relay. Anything you allow in Ask, or read with AI, goes through it to non-Anthropic models. The default reading mode stays **on this machine**.
- **Cross-check scope:** the AI + OCR cross-check compares **amounts only**. Dates and descriptions are not compared.
- **Small token uses:** the Settings connection test isn't counted against the monthly cap (a few tokens per test).

## 7. Release-blocking defects

**None known.** Every defect found during RC1 preparation is fixed and covered by a test:
- consent resend via repeated answers;
- unshared source labelled as a record;
- AI schema handling;
- secrets scanner.

Things only you can confirm, which are why G3 stays open:
- real-statement accuracy for each bank (checklist B2);
- whether the forecast and safe-to-spend match your reality (C5).

## 8. Your acceptance

Run `docs/qa/rc1-acceptance-checklist.md` (≈75 min, one pass). Then tell me per gate, e.g. "accept 5a G3". Nothing is recorded until you do.
