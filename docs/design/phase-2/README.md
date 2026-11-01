# Finsight — Phase 2 Design Note: Statement Import Pipeline (G1)

| | |
|---|---|
| Status | **G1 APPROVED 2026-11-01 — GO with minor clarifications** (C1–C5, folded in below; no further approval cycle). |
| Baseline | SRS v0.6 (unchanged; not reopened), SDLC v0.5 (no CI; `make verify`), accounting-model v1.1, Phase 1 schema §8 attachment points |
| Date | 2026-11-01 |
| Carried in | W-01 (money modules ≥ 95% before Phase 2 G2 exit); G3 owner acceptance of Phase 1 still pending; CR-F12 and CR-F17 land here |

This note records only the implementation decisions for the import pipeline. Every approved requirement stays as written (FR-IMP-*, FR-INC-03..15, INV-*, AT-*). Statutory tables (FR-STAT), FX and data completeness keep the Phase 1 attachment points (§8 below) and don't need a separate design.

## 1. Pipeline

```
 upload (API, authenticated)                       worker (1 process, 1 job at a time)
 ───────────────────────────                       ───────────────────────────────────────────────
 file ─► size/type/magic check ─► sha256 ─► dup?  ┌► classify: CSV | PDF(text) | PDF(scan) | image
           PDF encrypted? ─► password (form or    │      │
           saved per bank) ─► decrypt locally     │      ├─ CSV ............ T0 CSV profile
           store original + working copy (0600)   │      ├─ PDF text ....... T1 detect() → parser.parse()
           document row + job(queued) ────────────┘      ├─ PDF scan/image . T2 OCR (ocrmypdf/tesseract eng+msa, --jobs 1) → T1 parsers
                                                         └─ nobody claims ... unknown layout
                                                                │
              ┌──────────── validate (same checks for every tier) ◄─┘
              │  profile-declared checks · balance anchor · completeness · duplicates
              ▼
      pass ──────────────► STAGED statement (lines + evidence + validation report)
      fail, known parser ► DRIFT: stop. Options: approve Claude for THIS document / manual (T4) / wait for parser fix
      unknown, AI off ───► T4 manual entry in review UI
      unknown, AI on ────► ask (default) or auto ─► T3 Claude ─► same schema + validate ─► STAGED (never trusted)
              │
              ▼
   REVIEW UI: page image + highlighted row · proposed treatment per line · match candidates · edit (T4)
              │  user accepts lines / statement
              ▼
   POST via domain services (transactions/funds/income/cards) ─► ledger.service only ─► posting_evidence = statement_reconciled
              ▼
   ledger balance at period end vs printed closing → "reconciled" or gap shown (never plugged)
```

**Decisions**

| # | Decision |
|---|---|
| D1 | **Formats.** CSV (T0), PDF with text layer (T1), scanned PDF/PNG/JPEG (T2 → same parsers). Limits: 25 MB, 60 pages, 40 MP per image. Magic bytes are checked, not the extension. XLSX remains C (out). |
| D2 | **Password-protected PDF (C1).** Decryption happens **on the Finsight application server**, in the API process, during the upload request (`pikepdf`). That is the machine running the API: the owner's laptop in local dev, or whichever server the owner later runs it on. It is **not** done in the browser, so the file and password travel to the server over the same authenticated, same-origin connection as every other request. A wrong password fails at once and never becomes a job. The **encrypted original** is kept as evidence. The **decrypted working copy** is temporary: it is written to `/data/uploads/work/<opaque-uuid>.pdf` (directory 0700, file 0600, outside the web root, never served directly) and is **deleted** once the statement is posted or rejected, when the document is deleted, or after 14 days without activity (a worker sweep). Page images for review are rendered from it on demand and never stored. After deletion, viewing pages again needs the password (or the saved one). The password is held in memory for the request only and is never logged, stored on a job or sent to Claude. Optional "remember for this bank" stores it AES-GCM-encrypted with `FINSIGHT_DOCUMENT_KEY`; without that key the option is hidden. These are PDF passwords, never banking credentials (FR-IMP-19). |
| D3 | **Libraries.** `pikepdf` (decrypt/repair), `pdfplumber` (words + coordinates), `pypdfium2` (page → PNG for the review UI), `ocrmypdf` + Tesseract `eng+msa` (T2), `anthropic` SDK (T3, behind a provider interface for FR-IMP-17). PyMuPDF is avoided (AGPL). |
| D4 | **The review UI shows server-rendered page PNGs**, not an embedded PDF viewer. It uses `GET /documents/{id}/pages/{n}` (authenticated, `no-store`, opaque ID) and highlights the row's bounding box client-side. No PDF JavaScript runs in the browser and the strict CSP stays. |

## 2. Parser architecture

```python
class StatementParser(Protocol):
    id: str                 # "maybank.savings.v1"
    profile: Profile        # which fields this issuer prints (FR-IMP-08f)
    def detect(doc: ParsedDoc) -> Detection | None   # fingerprint score + layout signature
    def parse(doc: ParsedDoc) -> ExtractedStatement   # common schema; unknown → None (FR-IMP-06)
```

- **Plugins** live in `finsight/imports/parsers/<bank>_<product>.py` and are registered in a list. Adding a bank means adding one file, a profile and golden fixtures. CSV profiles use the same interface: column mapping, date format, sign convention.
- **Detection** scores fingerprints: header text, institution name, column headings, page-1 anchors. The highest score above a threshold wins. Two parsers claiming one document → ambiguous → review.
- **Layout signature.** A hash of the structural markers (column headers, section titles, their order) is stored per statement. If the parser claims a document but its signature isn't in that parser's known set, or validation fails, the document is in **drift** (FR-IMP-04f).
- **Golden fixtures:** `tests/fixtures/statements/<parser>/<case>.{pdf,csv}` + `<case>.truth.json`. Fixtures are synthetic or owner-redacted only and are covered by the secrets scan. A parser is "supported" only when its golden tests pass (FR-IMP-21).
- **Accuracy harness** (`finsight eval-extraction`, FR-IMP-08d/18): per-field accuracy for date, amount, direction, description and type, per tier, against `truth.json`. It writes to `docs/qa/evidence/phase-2/extraction-accuracy.txt`. It can also run against a **local, git-ignored** directory of the owner's real documents and ground truth, so real accuracy is measured without committing real data. Tier telemetry per statement supports FR-IMP-22.
- **Built first:** generic CSV profile mapping, a synthetic reference PDF layout that proves the T1/T2 path end to end, then **Maybank savings and Maybank card** as soon as redacted samples exist (risk R1).

## 3. Validation and reconciliation (one engine for every tier)

Each check returns `pass | fail | n/a (not printed)`. The full report is stored on the statement (FR-IMP-08f).

| Group | Checks |
|---|---|
| Balance | Bank/eWallet: opening + Σcr − Σdr = closing. Card: the FR-IMP-08b component equation. Printed debit/credit totals = Σ rows. |
| Running balance | Row-by-row continuity, only where printed (AT-118) |
| Components | Each printed subtotal (fees, interest/hibah, refunds, reversals, BT, cash advance, instalments, adjustments) = Σ typed rows. This catches compensating errors (AT-117). |
| Completeness | Page sequence; every transaction-section page parsed; printed row count; dates inside the period (or flagged prior-period); duplicate rows; orphan lines that look like transactions (AT-119) |
| Continuity | Opening = the previous imported statement's closing for the same account (also a balance anchor) |
| Sanity | Signs and direction, MYR settled amount present (an unsettled foreign row is not postable, AT-104), the account's masked number matches the chosen account |

**Status rule:**
- **Ready** = all applicable checks pass **and** there is at least one balance anchor (FR-IMP-08g).
- **Unanchored** = no anchor exists. The statement is accepted only through explicit user confirmation (AT-132).
- **Failed** = blocks bulk accept. The user fixes rows (T4, every edit audited), or records a **reconciliation exception** with a reason. The difference stays visible on the statement and the account and is never plugged (FR-IMP-10).

**Reconciliation status is a separate, explicit field (C2)** and is never collapsed into "reconciled":

| `reconciliation_status` | Meaning | Shown as |
|---|---|---|
| `reconciled` | every applicable check passed, anchored | green "Reconciled" |
| `unanchored_confirmed` | no balance anchor; user confirmed the rows | amber "Unanchored — confirmed by you" |
| `exception_approved` | a check failed; user approved posting with a reason | amber "Exception approved" + the mismatch |
| `unresolved` | a check failed and no decision yet | red "Not reconciled" (nothing postable in bulk) |

An exception keeps: the failing checks and their expected/actual amounts (`validation`), the difference, the reason, who approved it and when, and the evidence (page + rows). It never sets the account's "statement-verified as of" date, it stays listed under Review until cleared, and a later correction (row edit or re-import) re-runs validation and can move it to `reconciled`.
- **Passing checks never means error-free.** Every statement still goes through review (D5).

## 4. Review before posting, matching and duplicate prevention

**D5 — Nothing posts without acceptance (FR-IMP-12).**
- Every line is staged with a **proposed treatment**. The user accepts per line, or with "accept all proposed" when the statement is Ready.
- `raw_text`, page and bounding box, the original extracted values (kept separately from user edits, for FR-IMP-13) and the tier are kept for good.

**Proposed treatments are deterministic, never by AI. Precedence:**
1. Exact duplicate (§4.3)
2. Match candidate (§4.2)
3. Parser line type: fee, interest, hibah, refund, reversal, instalment, cash advance, card payment received
4. A rule remembered from the user's own earlier decision for the same normalised description and account. Kept deliberately narrow; merchant categorisation stays Phase 3.
5. Fallback: a bank/card debit → "spend, uncategorised"; any unexplained credit → **unknown money (9100 unresolved)**, never income.

Transfer-like descriptors (TNG/eWallet reload, DuitNow/IBG to own name, "PAYMENT – THANK YOU", loan/financing payee) are **never** defaulted to spend. They are marked "needs decision", so card → TNG reloads cannot be counted as spending.

### 4.2 Statement-to-ledger matching (D6)

Candidates come from a deterministic search; **the user confirms every match** (equal amounts alone never force one, AT-09).

**Lines attach to postings (legs), not to events (C5).** An economic event has one posting per account it touches. Each statement line is evidence for exactly one leg on its own account, and the event is found through `posting.event_id`. So one event can collect evidence from several documents. Example: a manually entered AMEX → TNG reload RM200 has an AMEX leg (card liability +200) and a TNG leg (eWallet +200). The AMEX statement line attaches to the AMEX leg and the TNG statement line to the TNG leg. One transfer, two pieces of evidence, **zero new postings**, expense 0. Without the manual entry, the first imported line creates the reload event (both legs), and the second statement's line attaches to the existing leg. A leg already backed by a statement line is still a valid target for an overlapping statement (duplicate evidence), but never for a different transaction.

| Statement line | Searched for | Result on confirm |
|---|---|---|
| Any line | Unverified manual cash posting on the **same account**: exact amount, date −3…+5 days, not already linked | Line attached to the existing posting. **No new journal.** Evidence → `statement_reconciled`. |
| Amount differs from the manual entry | User picks the posting | **Replace**: reverse the manual entry (INV-09c) and post from the statement, in one correction group |
| Bank "payment to card" / card "payment received" | The other leg of an existing card-repayment event, or a staged line on the other account | First import creates the repayment event (both legs). The second statement's line attaches to the existing leg. |
| Card/bank "TNG reload" / TNG "reload received" | Same pairing via the reload event | eWallet asset +, card/bank −, **expense 0** |
| Bank credit ≈ expected salary | Provisional salary deposit or income record for the source (Phase 1 income service) | Linked as the deposit, so salary is counted once (INV-07, AT-86/129) |
| Credit from a person with open receivables | Open reimbursable portions for that person | `reimbursement_received` (partial allowed); never auto-allocated to the card (AT-108) |
| Credit from a known held/unresolved counterparty | Open held/unresolved funds | Fund-tagged receipt (Phase 1 pass-through flows) |

Automatic matching without confirmation, salary/payday detection and cross-statement pass-through detection stay **Phase 3** (FR-MATCH). Phase 2 only proposes candidates.

### 4.3 Duplicate prevention (FR-IMP-09, INV-02, AT-16/30)

| Case | Rule |
|---|---|
| Same file uploaded again | `document.sha256` unique → `409 duplicate_document` with a link to the existing one |
| Same statement, different bytes (re-downloaded) and **overlapping periods (C3)** | **Never rejected at statement level.** Dedup is per transaction. Each line gets a fingerprint `(account, txn_date, amount, direction, normalised description, ordinal among identical same-day rows)`. A line whose fingerprint already backs a posting is proposed `duplicate`: it is **attached to that posting as extra evidence** (provenance: both statements, pages and rows are kept) and posts nothing. Non-duplicate lines in the same statement import normally. A statement with the same account, period and closing as an earlier one is labelled "probably a re-download of …", which is information only. The user can override a duplicate proposal with a reason (audited). |
| Hard guard (DB) | A line **creates** a posting (`link_kind = 'created'`) or **attaches** to one (`'matched'` / `'duplicate'`). Unique index: one `created` line per posting, and one link per (statement, posting). An existing posting can gain evidence from many statements but is never created twice. |
| Double-click / retry | Accept and post endpoints require `Idempotency-Key` (UUID, advisory lock; CR-F17 extended to all import writes) |

**Undo after posting.** "Unmatch/rematch" and "reverse + corrected replacement" in one audited correction group (INV-09b, AT-154 workflow). A plain reversal of a statement-reconciled posting stays refused, as in Phase 1.

## 5. AI fallback (T3)

- **AI off** (default): the Claude client isn't constructed. Every call goes through one `extraction_provider` gate, which raises if AI is off. AT-78 runs the whole pipeline with outbound sockets blocked and asserts zero connections.
- `unknown_layout_ai = ask` (default) or `auto`. **Drift always requires per-document approval**, recorded as `document.ai_consent = approved` (who, when, which pages), even when it is `auto` (AT-121).
- The consent screen states what will be sent (page count, document type) before anything leaves the machine. Only the pages needed are sent, after decryption; the PDF password is never sent.
- Claude returns **structured output** in the same `ExtractedStatement` schema (Pydantic-validated). It is then validated exactly like a parser (FR-IMP-04c) and staged for review.
- **Claude never posts, matches or computes balances.** Invalid JSON or a schema failure → one retry, then T4 (AT-23/24).
- Defaults: Sonnet for extraction, configurable. Token and cost per call are logged on the job. Cross-check mode (FR-IMP-04d, S) reuses the same path to show diffs.

## 6. Background processing

| Item | Decision |
|---|---|
| Queue | `import_job` table, claimed with `FOR UPDATE SKIP LOCKED` (ADR-0005). The worker is `finsight worker`, the same image as the API, and a new `worker` service in compose. |
| States | `queued → running → succeeded | failed | cancelled` (job). Document status: `uploaded → extracting → staged | drift | needs_manual | awaiting_ai_consent → reviewed → posted | rejected` |
| Concurrency | **1 job at a time**. OCR is sequential (`--jobs 1`, `OMP_THREAD_LIMIT=1`), which suits a 2-vCPU/4-GB host. |
| Limits | Per-stage timeouts: parse 2 min, OCR 10 min, Claude 3 min. The OCR subprocess runs under `RLIMIT_AS` 1.5 GB, with a temp dir that is always cleaned. Pillow `MAX_IMAGE_PIXELS` is set. The worker runs non-root. |
| Leases | `lease_until` with a 30 s heartbeat. Expired lease (crash) → requeued. |
| Retries | Max 3, exponential backoff, **transient errors only** (OCR crash, Claude 429/5xx, timeouts). A validation failure is an outcome, not an error, and is never retried. |
| Cancel | `cancel_requested` is checked between stages and kills a running subprocess. The file is kept until the user deletes the document; a document with posted lines can't be deleted. |
| UI | Statements & Imports screen polls job and document status. Errors show a code and plain text, never a stack trace. |

## 7. Maintainability

- **Step 0, before any endpoint:** split `routes.py` (1,189 lines) into `finsight/<module>/router.py`, following the existing `security/router.py`. `routes.py` becomes a ~20-line aggregator. This is a pure move; the test suite and UAT must stay green.
- **New module `finsight/imports/`:** `models`, `storage`, `pdf` (decrypt/text/render), `ocr`, `parsers/`, `validation`, `staging`, `matching`, `posting`, `ai`, `worker`, `router`.
- `imports` has **no ledger write access**. Posting goes through the existing domain services, with `journal.source = 'import'`.
- Card statements update `card_cycle` and `reported_figure` (source `statement`, with a `document_id`) through `cards.service`. That is where CR-F12 is fixed.
- Payslips reuse the pipeline: `document.kind = payslip`, payroll validator (FR-INC-10), posting through `income.service`.

## 8. Schema (migration `0005_documents_imports`, additive only)

```sql
document (id uuid pk, kind text check (kind in ('bank_statement','card_statement','ewallet_statement','payslip','other','unknown')),
  original_name text, mime text, size_bytes int, sha256 char(64) unique, storage_key text, work_key text,
  encrypted bool, page_count int, status text, institution_id uuid null, financial_account_id uuid null,
  parser_id text null, parser_version text null, tier text check (tier in ('T0','T1','T2','T3','T4')) null,
  layout_signature text null, ai_consent text default 'none' check (ai_consent in ('none','approved','declined')),
  ai_consent_at timestamptz null, error_code text null, uploaded_at timestamptz default now())

import_job (id uuid pk, document_id uuid fk, stage text, state text, attempts int default 0, max_attempts int default 3,
  run_after timestamptz, lease_until timestamptz null, cancel_requested bool default false, error_code text, error_detail text,
  ai_tokens_in int null, ai_tokens_out int null, created_at, started_at, finished_at)

statement (id uuid pk, document_id uuid fk, financial_account_id uuid fk, statement_type text,
  period_start date, period_end date, issue_date date null, due_date date null,
  opening_balance numeric(18,2) null, closing_balance numeric(18,2) null, printed jsonb,   -- printed totals/components/min payment/limit
  validation jsonb, readiness text check (readiness in ('ready','unanchored','failed')),
  reconciliation_status text check (reconciliation_status in ('reconciled','unanchored_confirmed','exception_approved','unresolved')),
  exception_reason text null, exception_difference numeric(18,2) null, exception_approved_at timestamptz null,
  status text check (status in ('staged','posted','rejected')), tier text, probable_redownload_of uuid null)
-- also: unique (statement_id, posting_id) enforced through statement_line_link + statement_line (trigger)

statement_line (id uuid pk, statement_id uuid fk, line_no int, page int, bbox jsonb, raw_text text,
  txn_date date, posting_date date null, description text, amount numeric(18,2) check (amount > 0),
  direction text check (direction in ('debit','credit')), running_balance numeric(18,2) null,
  line_type text, original_currency char(3) null, original_amount numeric(18,2) null,
  extracted jsonb,            -- values as extracted, before any user edit (FR-IMP-13)
  fingerprint text, tier text, state text check (state in ('staged','duplicate','ignored','posted')),
  proposal jsonb, event_id uuid null references transaction_event)

statement_line_link (statement_line_id uuid fk, posting_id uuid fk references posting,
  link_kind text check (link_kind in ('created','matched','duplicate')), override_reason text null, created_at,
  primary key (statement_line_id),
  unique index on (posting_id) where link_kind = 'created')     -- a posting is created by at most one line

saved_pdf_password (institution_id uuid pk, ciphertext bytea, created_at)
description_rule (id uuid pk, financial_account_id uuid, normalised_description text, treatment jsonb, unique(...))

-- attachment points already designed in Phase 1:
alter posting_evidence add fk statement_line_id → statement_line;
alter reported_figure add fk document_id → document;
```

Payslip staging (`payslip`, `payslip_line`) follows the same pattern in a later migration `0006`. FX uses only the `original_*` columns plus a separate FX-fee line; the ledger stays MYR.

## 9. Acceptance tests (Phase 2 exit, all in `make verify`)

| ID | End-to-end test (synthetic fixtures, real Postgres, real worker) | SRS |
|---|---|---|
| E2E-01 | Upload a synthetic bank PDF with AI off → T1 → Ready → accept all → the ledger matches truth.json line for line. Ledger balance at period end = printed closing. `finsight check` clean, zero outbound calls. | AT-71/78/29, FR-IMP-22 |
| E2E-02 | Same statement as an encrypted PDF (correct / wrong password) | AT-76, AT-28 |
| E2E-03 | Scanned PDF and JPEG of the same layout → T2 → identical lines. **Mandatory for G2 (C4):** must have actually run and passed; a skip (Tesseract missing) is reported as `OCR: SKIPPED — NOT PASSED` in `SUMMARY.txt`, makes `make verify` exit non-zero for G2, and OCR code is excluded from coverage credit when skipped. | AT-72 |
| E2E-04 | CSV with balances → Ready. CSV without balances → Unanchored, needs confirmation. | AT-77/131/132 |
| E2E-05 | Planted faults: broken running balance, fee subtotal mismatch with a correct total, missing page → each Failed, nothing posted | AT-117/118/119/74 |
| E2E-06 | Known parser on a drifted fixture with AI **on** → status `drift`, zero Claude calls until approval. After approval (Claude client stubbed): staged, validated, reviewed. | AT-121/73/74 |
| E2E-07 | Re-upload the same file; re-downloaded copy; overlapping next statement → no new postings, duplicates linked | AT-30/16, INV-02 |
| E2E-08 | Manual RM50 spend entered earlier, then imported → matched and confirmed, still one posting, evidence `statement_reconciled` | FR-IMP-09, INV-03 |
| E2E-09 | Bank statement (payment to card) + card statement (payment received) → one repayment, no expense. Card → TNG reload + TNG statement → expense 0, then TNG parking RM8 → expense 8. **C5:** manual AMEX → TNG reload, then the AMEX statement, then the TNG statement → one event, two attached lines, zero new postings. | AT-01/02/58 |
| E2E-07b | **C3:** statement B overlaps A by 10 days with 3 shared and 5 new lines → 3 attached as duplicate evidence, 5 posted; ledger = union, no double count | INV-02 |
| E2E-05b | **C2:** failed statement approved as an exception → status `exception_approved` with difference and reason, distinct in API and UI, account not marked statement-verified | FR-IMP-10 |
| E2E-02b | **C1:** decrypted working copy exists only under `work/` with 0600, removed after post/reject/delete and by the sweep; password absent from DB, logs and jobs | FR-IMP-03 |
| E2E-10 | Imported salary credit linked to the existing provisional salary / payslip → salary once, correction journal has zero cash lines | AT-86/129/120 |
| E2E-11 | Colleague credits for the ZUS share → reimbursement_received. Father's RM3,000 credit → unresolved, NW provisional. | AT-05/130 |
| E2E-12 | Card statement → card cycle figures + reported figures. Minimum from the statement; billed EPP not added again. | AT-136 |
| E2E-13 | Unmatch/rematch and replace-with-correction on an imported line; a plain reversal is refused | AT-154, INV-09b |
| E2E-14 | Worker: crash mid-job → lease expiry → retried once. Cancel during OCR → cancelled, subprocess gone. Two documents queued → processed one after another. | AT-25, FR-IMP-14 |
| E2E-15 | Document and page endpoints without a session, or with a guessed ID → denied, `no-store` | AT-27/127 |
| PROP-I | **Hypothesis:** a random event stream is rendered into a synthetic statement, then imported and posted. Every Phase 1 invariant holds, ledger = model, re-import adds nothing. | INV-01..12, INV-02 |
| UAT-P2 | Playwright: upload → progress → review (page image + row highlight) → match → accept → dashboard figures as expected | FR-IMP-11 |

**Phase 2 G2 exit** also requires:
- W-01 met: money modules ≥ 95%.
- OCR end-to-end test actually passed (C4).
- The G2 report states: measured extraction accuracy per tier, reconciliation results, duplicate-prevention results, OCR results, AI-disabled results, and **whether any real bank-specific parser has been validated** (or not, if no samples arrived).
- Golden tests pass for every parser claimed as supported.
- The accuracy report is kept as evidence.

## 10. Build order (each increment ends with `make verify` green)

| Step | Scope |
|---|---|
| 0 | `routes.py` split; W-01 coverage top-up |
| 1 | Documents, upload, storage, decrypt, worker/jobs, page rendering |
| 2 | Statement schema, validation engine, CSV profiles, reference PDF parser, golden harness, accuracy harness |
| 3 | Staging, review UI, proposals, matching, duplicates, posting, correction workflow |
| 4 | T2 OCR |
| 5 | T3 Claude, consent/drift, AI settings |
| 6 | Card statement → cycles; payslip import; FX; statutory tables (verified rows only, OI-14) |
| 7 | Real bank parsers as redacted samples arrive (Maybank first) |

## 11. Implementation risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | **No redacted real samples yet (OI-07).** No real bank parser can be claimed and FR-IMP-22 can't be measured; the pipeline will be proven on synthetic layouts. | Owner provides redacted Maybank savings + card statements (PDF; CSV if offered) early. The local git-ignored eval directory measures accuracy on real documents. |
| R2 | Redaction changes text/layout, so a parser built from a redacted sample may drift on the real one | Drift detection + the local real-document eval. Drift never auto-sends to Claude. |
| R3 | OCR accuracy on scans is modest; T2 statements often fail validation | Expected: they land in review (T4 edit). Not counted towards the 90% target, which is for digital statements. |
| R4 | Match proposals wrong (similar amounts and dates) | The user always confirms; DB uniqueness prevents double-linking; unmatch is available |
| R5 | Bundling Tesseract/OCRmyPDF adds ~400 MB to the image; memory pressure on a 4-GB host | One job at a time, `--jobs 1`, RLIMIT, page cap. On macOS dev, `brew install tesseract tesseract-lang ocrmypdf` (OCR tests skip with a clear message only if they're missing, and `make verify` reports the skip). |
| R6 | Malicious or odd PDFs (parser bugs, decompression bombs) | Parsing only in the worker, with limits and timeouts; magic-byte checks; pip-audit on pikepdf/pdfminer |
| R7 | Phase 2 is the largest phase | Increments above; G2 once at the end, not per increment |

## 12. Implementation notes (as built, 2026-11-01)

Deviations and refinements found while building; none changes an approved requirement.

| Item | As built | Why |
|---|---|---|
| OCR engine (D3) | Pages rasterised with pdfium and read with **Tesseract word-level TSV** directly; OCRmyPDF not used | Same recognition engine, no Ghostscript, lighter on a 4-GB host; words keep coordinates so OCR feeds the same parsers |
| Duplicate rule (§4.3, C3) | Content key `(account, date, amount, direction, description)` **plus the printed running balance when both rows have one**. Without balances, the n-th identical row matches the n-th identical row of the earlier statement, and is automatic only on days strictly inside that statement's period; on its first/last day the owner confirms | **D-12** (found by the property test): two identical same-day purchases split across two statements were collapsed into one |
| Drift (FR-IMP-04f) | Drift = the layout signature is unknown, the parser fails, or a **figure** check fails. A missing owner choice (which account, which employer, an unrecognised payslip label) is not drift | Avoids "layout may have changed" when nothing about the layout changed |
| Card statements → card cycle (AT-136) | Recorded only from `reconciled` / `unanchored_confirmed` statements; figures that don't fit a cycle (e.g. minimum > balance) are reported as "not recorded: reason" and never block posting the rows | Figures are never forced |
| Payslips (FR-INC-03..10) | Same pipeline; `payslip_import` + items (migration 0006); payroll validation (gross, total deductions, net, label mapping, YTD continuity within the calendar year); posting through `income.service` (payslip-first record, or non-cash breakdown of an existing deposit) | Salary counted once (INV-07); statutory cross-check (FR-INC-11) waits for verified FR-STAT rows (OI-14) |
| CSV amounts | CSV accepts 0–2 decimals (`113.5`); PDF/OCR text stays strictly 2 decimals | Bank exports drop trailing zeros; a misread PDF amount must never pass |
| Worker | Loads every ORM model at start; a failing iteration never stops the loop; SIGTERM/SIGINT stop it cleanly | **D-11** (found by UAT): a cold worker crashed on an unregistered table |
