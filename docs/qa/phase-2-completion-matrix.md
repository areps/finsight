# Finsight — Phase 2 Completion Matrix (SRS v0.6 audit)

| | |
|---|---|
| Date | 2026-11-01 |
| Baseline | SRS v0.6 requirements scheduled for Phase 2 (`Ph` = 2, `2–5`, `all`), design `docs/design/phase-2/README.md` |
| Status | **Phase 2 G2 pending** (owner decision 2026-11-01: real-world document processing and the outstanding Musts first) |

Legend:
- **Done**: built and covered by passing tests in `make verify`.
- **Partial**: some of it is built; the gap is named.
- **Incomplete**: Must, not built yet, and not dependent on real samples.
- **Blocked**: needs the owner's real samples or an API key.
- **Optional/Deferred**: S/C priority; deferral or waiver proposed.

Evidence kinds are kept separate:
- *synthetic*: tests on Finsight's own fictional layouts.
- *real*: tests on the owner's documents. **There are none yet.**
- *mocked AI*: a stub provider stands in for Claude.
- *live AI*: a real Claude API call. **None made yet.**

## Done (Must)

| Requirement | Evidence |
|---|---|
| FR-IMP-01, 01a, 03, 04, 04a, 04b, 04f, 04g, 06, 07, 08, 08a, 08b, 08c, 08e, 08f, 08g, 09, 10, 11, 12, 14, 18, 19, 20, 21 | 21 extraction + 31 end-to-end + 2 property tests, UAT-P2-01..10 (synthetic) |
| FR-IMP-02 document type (bank / card / eWallet / payslip) | Parser claims set the type. *Loan documents are Phase 4 (FR-IMP-15).* |
| FR-IMP-04c T3 validated like a parser, never trusted | `test_drift_is_never_sent_to_claude_without_approval`, `test_invalid_ai_output_*` (**mocked AI**) |
| FR-IMP-08d accuracy measured separately from reconciliation | `finsight eval-extraction`; `extraction-accuracy.txt` (**synthetic only**) |
| FR-ACC-03 adapter architecture | parser plugin registry + CSV profiles |
| FR-ACC-04 / FR-IMP-21 no support claim without golden tests | `supported=False` on every synthetic layout; report lists 0 real parsers |
| FR-INC-03, 04, 05, 06, 07, 09, 10, 12, 13, 14, 15, 19 | `test_imports_payslips.py` (7 tests), UAT-P2-10 (synthetic) |
| FR-FX-02, 03 | `test_foreign_card_row_posts_settled_myr_and_fx_fee_separately` |
| NFR-AI-01 global AI switch; AI off = zero outbound calls | socket-guard tests; server switch + owner switch |
| FR-AI-05 never invent / auto-confirm / post | T3 output staged for review; matches always need confirmation |
| FR-UI-06 nav entry "Statements & Imports" | UI |

## Partial (Must) — gap named

| Requirement | Built | Gap |
|---|---|---|
| FR-IMP-05 field extraction | period, dates, balances, minimum, credit limit, rows, components, FX | **available credit** and **current outstanding** aren't extracted by the reference parsers. Real parsers must take every printed field. |
| FR-FX-01 per-transaction FX record | original currency + amount, settled MYR, FX fee row | **stated exchange rate** not stored; **derived rate** not shown |
| FR-FX-04 unsettled foreign txn not posted | schema requires a settled MYR amount; statements only list settled rows | no explicit "pending foreign" handling (comes with real card layouts) |
| FR-INC-08 zakat via payroll | posted to zakat (5870), separate from other deductions | **tax-rebate-eligible flag (owner-confirmed)** missing |
| FR-INC-20 worker status / SKBBK participation, inferred from payslips | stored and effective-dated (Phase 1) | **not inferred from payslips**; AT-133/134/135 not implemented |
| NFR-AI-02 configurable model per task | extraction model via `FINSIGHT_AI_EXTRACTION_MODEL` | not shown or set in Settings; no per-task table |
| NFR-AI-03 token + cost tracking, monthly cap, retry limits | tokens per job, max 3 attempts | **no cost figure, no monthly spend cap** |
| NFR-AI-04 cache AI results by document hash; never re-send a duplicate | identical files refused at upload | **a retried AI job can re-send the same document** |
| FR-UI-08 every number explainable | review → transaction link | imported-statement figures aren't linked from the account screens |

## Incomplete (Must) — not dependent on real samples

| Requirement | Plan |
|---|---|
| **FR-STAT-01..06** effective-dated statutory rules engine | Rule-set tables keyed by `(rule, effective_from, effective_to)`, each with source URL, review date and verification status [O]/[S]/[P]. Lookup always by pay-period date; a missing period gives "rule not loaded". Load **only [O] official rows**: PERKESO ceiling RM6,000 (from 2024-10-01), the SKBBK phase rates and dates, the SOCSO Act 4 top band. EPF Third Schedule and the EIS (Act 800) table are [S] and stay **not loaded** (OI-14) until the official PDFs are verified. Never a plain percentage (FR-STAT-03). Payslip values remain the truth (FR-STAT-04). |
| FR-STAT-05 PCB never shown as final tax | wording audit of the income/payslip screens + a test |
| **FR-DATA-01..04** data completeness and freshness | Per account: latest statement, missing periods (gaps between statement periods), balance confirmed (statement `reconciled` with ledger agreeing), rows pending review, reconciliation status (incl. `exception_approved`). Freshness line ("Maybank current to 25 Oct"). Nothing shown as verified unless it is. |
| **FR-ONB-05** completeness indicators everywhere | extend the existing dashboard completeness prompts with FR-DATA items + one-click links |
| FR-INC-20 / AT-133..135 | SKBBK participation inferred from posted payslips; a foreign worker without SKBBK gets a "check with HR" warning |
| NFR-AI-03 / 04 | cost per call (published per-token prices kept as configuration, not hardcoded), monthly cap that blocks T3, cache AI output by document hash |

## Blocked by real samples or an API key

| Requirement | Needs |
|---|---|
| FR-ACC-02 Maybank savings / AMEX / Mastercard parsers (then UOB, Alliance, CIMB, RHB, TNG) | owner's local statement samples (workflow: `docs/qa/real-sample-workflow.md`) |
| FR-IMP-22 ≥ 90% routine statements with zero AI calls | real parsers + several months of real statements |
| FR-IMP-08d / 18 **real** accuracy | owner-verified ground truth for real samples |
| Real employer payslip parser (FR-INC-03 T1) | owner's payslip sample |
| FR-IMP-04c with **live** Claude | `FINSIGHT_ANTHROPIC_API_KEY` + a controlled (synthetic) test document |

## Optional/Deferred (S/C) — proposed disposition

| Requirement | P | Proposal |
|---|---|---|
| FR-IMP-04d cross-check mode (parser vs Claude diff) | S | **Defer** until an API key exists. It is only useful with live AI. |
| FR-IMP-04e AI-assisted parser authoring | S | **Met as a process**: real parsers are written with Claude's help at dev time from local samples. Nothing runs at runtime. |
| FR-IMP-13 record corrections | S | **Done**: originals kept beside edits; description rules |
| FR-IMP-17 provider-swappable extraction | S | **Done**: `ExtractionProvider` interface |
| FR-INC-11 statutory cross-check (warn-only) | S | **Partly possible after FR-STAT**: only where official rows are loaded (wages ≥ ceiling). Otherwise "not checked: rule not loaded". |
| FR-STAT-07 settings list of rule sets + owner update without code | S | **Do with FR-STAT**: a read-only list in Settings, plus `finsight rules import <official CSV>` |
| NFR-AI-05 delete source documents on demand | S | **Partial**: unposted documents can be deleted. Proposal: allow deleting a posted document's *file* while keeping its rows and provenance. |
| FR-AI-01 (Phase 2 part = extraction fallback) | M (2–5) | Phase 2 part done (mocked). Intelligence features are Phases 3–5. |

**Not deferred:** every Must above stays in Phase 2 scope. No waiver is proposed for any Must.
