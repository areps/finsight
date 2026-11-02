# Finsight — Phase 2 Interim Test Report (statement & payslip import)

| | |
|---|---|
| Date | 2026-11-01 (interim); **G2 closed by the owner 2026-11-02** — conditional, waivers W-P2-01..08 approved (`phase-2-waiver-proposals.md`); final evidence: `make verify` PASS on `d8f97a6` |
| Design | `docs/design/phase-2/README.md` (G1 approved 2026-11-01, C1–C5; §12 as-built notes) |
| Reproduce | `make verify` → evidence in `docs/qa/evidence/phase-2/` (`SUMMARY.txt`) |
| CI | None (owner decision). Nothing here claims a remote CI run. |

## 1. Results (`make verify`)

| Check | Result |
|---|---|
| Backend tests (real PostgreSQL, incl. Hypothesis) | see `pytest-coverage.txt` (125 passed in the last complete run) |
| Local OCR end to end (C4, mandatory, never skipped) | PASS — Tesseract; evidence run used English only. **Update 2026-11-01:** Malay pack installed by the owner; OCR now runs `eng+msa`, all 9 OCR tests re-run and pass, T2 accuracy unchanged (95.5%) |
| Browser UAT (Playwright) | Phase 1 14/14 + Phase 2 10/10; `finsight check` clean afterwards |
| Migrations 0005/0006 upgrade → downgrade → upgrade, `alembic check` | PASS |
| S1–S8 worked examples, bandit, pip-audit, pnpm audit, secrets scan, tsc, web build | PASS |
| Coverage | all backend 88%; **money modules 97% (W-01 target 95%: met)**; HTTP routers 85% |

## 2. Extraction accuracy (`extraction-accuracy.txt`, no AI calls)

| Tier | Documents | Rows | Field accuracy (date / amount / direction / description) | Reconciled ready |
|---|---|---|---|---|
| T0 CSV | 2 | 20 | 100% | 1/2 (the other is a no-balance CSV → unanchored, by design) |
| T1 PDF text | 3 | 27 | 100% | 3/3 |
| T2 local OCR | 5 | 44 | 95.5% | 4/5 |

The T2 miss is a deliberately degraded photo (150 dpi, skew, noise, heavy JPEG). OCR dropped 2 of 10 rows and validation correctly marked it `failed`; it would never post as reconciled. A golden test asserts this for every fixture: if the rows differ from the ground truth, the statement must not be `ready`.

**Caveat:** every document is a synthetic layout. **No real bank- or employer-specific parser has been validated.** There are no redacted samples yet (OI-07), so FR-IMP-22 (≥ 90% routine statements with zero AI calls) cannot be measured.

## 3. What the tests demonstrate

| Area | Tests | Requirement |
|---|---|---|
| Upload → worker → review → post → ledger | bank PDF end to end; balance = printed closing; journals `source=import`; evidence `statement_reconciled` | AT-71, AT-29, FR-IMP-12 |
| AI disabled = zero outbound calls | socket guard on the full pipeline; unknown layout → manual; consent refused while AI is off | AT-78, FR-IMP-04b/g |
| Drift needs per-document approval | drifted layout, AI on and `auto` → no call until approved; then stub → staged T3, validated, not posted | AT-121, AT-73, FR-IMP-04c |
| Invalid AI output | retried once, then manual | AT-23/24 |
| Reconciliation & completeness | broken running balance; compensating error (fee subtotal) with a correct total; missing page with a correct balance; unanchored CSV; checks not printed = n/a | AT-117/118/119/131/132 |
| Exceptions stay visible (C2) | `exception_approved` with reason, difference, failing checks; never shown as reconciled | FR-IMP-10 |
| Duplicates & overlap (C3) | same file refused; re-download → all duplicate evidence; overlap → only new rows posted; override needs a reason; **property test: random statements split with random overlap → union posted exactly once, closing agrees, re-import adds nothing** | AT-30, AT-16, INV-02 |
| Multi-source evidence on one event (C5) | manual AMEX→TNG reload + AMEX statement + TNG statement → one event, zero new postings, expense 0 | AT-01/02/58 |
| Matching | manual entry matched only after confirmation; salary linked to payslip-first record (salary once) | AT-09, AT-86/129 |
| Controlled correction | reversal + replacement in one group; unmatch/rematch; replace a manual entry with a wrong amount; refused while another statement evidences it; plain reversal of imported cash refused | AT-154, INV-09b |
| Card statements | cycle actuals from the statement, earlier figures kept as a revision, components, reported figure | AT-136, CR-F12 |
| Payslips | T1 and OCR photo; EPF → retirement asset, PCB → tax, employer EPF not cash; doesn't add up → not postable; payslip after imported deposit → non-cash, bank unchanged; YTD continuity | AT-82/83/84/85/97/111/112/120/129 |
| FX | settled MYR posted, original currency kept, FX fee separate | AT-103 |
| Encrypted PDF & C1 | decrypted on the server; working copy 0600 in `work/`, deleted on post/reject and by the 14-day sweep; password nowhere in the DB | AT-76, FR-IMP-03 |
| Worker | crash/lease recovery, transient retry, cancel (kills OCR), cold start | AT-25, FR-IMP-14 |
| Access control | documents/pages need a session, opaque IDs, `no-store` | AT-27/127 |

## 4. Defects found and fixed in Phase 2

| ID | Sev | Found by | Defect | Fix / regression test |
|---|---|---|---|---|
| D-11 | 2 | UAT | A cold worker process crashed: not every ORM model was registered | Worker loads all models and survives a failing iteration; `test_worker_process_starts_cold_and_processes_a_job` |
| D-12 | **1** | property test | Two identical same-day rows split across statements were collapsed into one, so a real transaction would have been lost | Dedupe uses the printed running balance; without one it only auto-dedupes days strictly inside the earlier statement and otherwise asks; two regression tests |
| D-13 | 3 | property test | CSV amounts without trailing zeros (`113.5`) were rejected | CSV accepts 0–2 decimals; PDF/OCR text stays strict |
| D-14 | 3 | test | A card statement whose minimum exceeded its balance blocked posting the rows | Cycle recording reports "not recorded: reason" and never blocks the ledger rows |
| D-15 | 2 | UAT (UAT-06, intermittent) | FastAPI committed each request's transaction **after** sending the response, so an immediate re-fetch could read half-committed data (a fund shown open with RM0.00), and a commit failure could follow a 200 | DB session `scope="function"`: commit before the response; `test_transaction_commits_before_the_response_is_sent` covers every route |
| D-16 | **1** | property test | Buy RM0.01 / refund / buy again on one day: the repeat had the same content **and** running balance, so overlap dedupe could drop a real purchase; the duplicate-rows check also failed such a statement | Overlap is found by **aligning statements anchored on the printed opening balance**, with chronology; ambiguous alignments are asked, never assumed; duplicate rows warn only (a double read breaks the running balance). `test_repeated_purchase_at_the_same_balance_is_not_a_duplicate`; property test now asserts no loss and no double post with a truth-aware owner |
| — | 3 | code | Card keyword "FEE" matched inside "COFFEE"; OCR split a hyphen onto its own line | Word-boundary rules; line grouping by vertical overlap |

## 4a. Real Maybank statements (owner samples, local only)

| Document | Parser | Rows | Reconciliation on the real document | Accuracy |
|---|---|---|---|---|
| Maybank Islamic savings, 1 statement | `maybank.savings.v1` (T1) | 77 | balance equation ✓, debit/credit totals ✓, running balance every row ✓, 8/8 pages ✓, unread rows 0 | **not measured**: ground truth drafted, awaiting owner verification |
| Maybank Islamic VISA card, 1 statement | `maybank.card.v1` (T1) | 34 | balance equation ✓, debit/credit totals ✓, unread rows 0 | **not measured**: same |
| UOB VISA card, 1 statement | `uob.card.v1` (T1) | 48 | balance equation ✓, credit/payment total ✓, printed split ✓ (Retail Purchase incl. billed EPP; Debit/Fees; Cash Advance), end-of-statement marker ✓, 1 foreign-currency row captured | **not measured** |
| Alliance Bank, 2 cards on 1 statement | `alliance.card.v1` (T1) | 21 | Σ previous balances + charges − credits = CURRENT BALANCE ✓, Σ CHARGES THIS MONTH ✓ | **not measured** |

Evidence: `evidence/phase-2/real-samples.txt` (counts only). 0 AI calls. The real PDFs are under the git-ignored `data/samples/`; the guard in `check-secrets.sh` fails if any document is ever tracked. The parsers' committed golden tests use **synthetic replicas** of these layouts (fictional data), reported separately from real accuracy.

## 5. Not done (carried, not claimed)

- FR-STAT statutory rules engine and the FR-INC-11 payslip cross-check (warn-only). Rows are still unverified (OI-14), and payslip values are used as the truth.
- Real-sample **accuracy** (owner verifies the drafted truth); AMEX and Mastercard samples; employer payslip sample; FR-IMP-22 measurement over several months.
- Cross-check mode (FR-IMP-04d, S), dev-time parser authoring (FR-IMP-04e, S, a process), FR-DATA-01..04, FR-ONB-05.
- Claude T3 tested only with a stub; no real API call has been made (no key configured).
- Phase 1 G3 owner acceptance is still pending; Phase 2 G3 has not started.
