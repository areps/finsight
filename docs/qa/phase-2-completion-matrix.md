# Finsight — Phase 2 Completion Matrix (SRS v0.6 audit)

| | |
|---|---|
| Date | 2026-11-01 |
| Baseline | SRS v0.6 requirements scheduled for Phase 2 (`Ph` = 2, `2–5`, `all`), design `docs/design/phase-2/README.md` |
| Status | **Phase 2 G2 CLOSED 2026-11-02 by the owner — conditional, with waivers W-P2-01..08 approved.** Items I-1..I-8 remain open and tracked to their target phases. |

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
| **FR-STAT-01..06** effective-dated statutory register (added 2026-11-01, migration 0007) | `test_statutory.py`. Lookup by date; unloaded rules raise "rule not loaded"; the DB refuses to load a non-official row. Loaded **[O] only**: PERKESO ceiling RM6,000, Act 4 top band, SKBBK participation periods, YA2023–25 resident rates (reference). EPF Third Schedule, EIS table, Act 4 bands below the ceiling and YA2026 are **not loaded** (OI-14). PCB is labelled "not final tax" in the UI. |
| **FR-DATA-01..03**, **FR-ONB-05** completeness & freshness | `test_data_completeness.py`. Per account: latest statement, missing periods, statement-verified-as-of (only reconciled + ledger agrees), pending review, stale after 35 days. Shown on Accounts and as dashboard prompts with one-click fix. |
| **FR-INC-20 / AT-133..135** SKBBK participation | inferred `opted_in` from a local worker's payslip with SKBBK; foreign worker without SKBBK gets a warning but still posts; 1 Jun – 7 Jul 2026 mandatory window |
| **NFR-AI-03 / 04** AI usage controls | monthly token cap (blocks T3 → manual); cost only if prices are configured; validated T3 result cached on the document and reused, never re-sent; after invalid output a fresh approval is needed (`test_ai_result_is_cached_and_never_resent`, `test_monthly_ai_cap_stops_calls`) — **mocked AI** |
| **FR-UI-08 / FR-DATA-04** source evidence + verified labels | Every transaction shows "From statement / Partly verified / Not verified", and its source rows (document, page, row, printed text) link to the statement review. The dashboard shows how many accounts are statement-verified (`test_transactions_show_verification_and_link_back_to_the_statement_row`). |
| FR-INC-08 payroll zakat | posts to zakat (5870); tax-rebate flag owner-confirmed, null until confirmed (migration 0009, `test_payroll_zakat_is_zakat_and_rebate_flag_is_owner_confirmed`) |
| FR-FX-01 derived rate | settled MYR ÷ original amount, labelled "derived from the statement" |

## Partial (Must) — gap named

| Requirement | Built | Gap |
|---|---|---|
| FR-IMP-05 field extraction | period, dates, balances, minimum, credit limit, rows, components, FX | **available credit** and **current outstanding** aren't extracted by the reference parsers. Real parsers must take every printed field. |
| FR-FX-04 unsettled foreign txn not posted | schema requires a settled MYR amount; statements only list settled rows | no explicit "pending foreign" handling (comes with real card layouts) |
| NFR-AI-02 configurable model per task | extraction model via `FINSIGHT_AI_EXTRACTION_MODEL`, shown in Settings | the only Phase 2 AI task is extraction; per-task models (e.g. Haiku for classification) arrive with those Phase 3 tasks |
| FR-FX-01 stated exchange rate | derived rate shown | a rate **printed** on the statement isn't parsed by the reference parsers; real card parsers must capture it |

## G2 conditions (owner decision 2026-11-01)

| Condition | Status | Evidence |
|---|---|---|
| C1 drafted truth JSON is not independent evidence | **Kept**. Drafts stay `"verified": false` and are not counted. | `real-samples.txt` |
| C2 owner validation workflow, no JSON editing | **Built** (migration 0010). The review screen has: "Does this row match the document?" per row; "All unchecked rows on page N match" beside the page image; a header check; and "Mark statement as verified by me". Accuracy is measured against what the owner confirmed: edited fields, rows marked wrong, missed rows the owner added, extra rows the owner removed. Any later edit withdraws the verification. Report: `GET /imports/accuracy`; `finsight accuracy-report --out docs/qa/evidence/phase-2/owner-verified-accuracy.txt` (counts only). | `test_owner_validation.py`, UAT-P2-03b |
| C3 Alliance Platinum / Virtual | **Built**. There is one combined card account (liability). Every row keeps its card: name + last 4 digits; a full number is refused by the schema. This includes payments printed before the card-number line. The new check `per_card_totals` requires each card's rows to equal that card's printed charges, so a row on the wrong card fails even when the total balances. The card is shown on the review rows, in a per-card summary, and on each transaction's source evidence. The owner can reassign a row's card (only to cards on that statement). Verified on the owner's real Alliance statement: 21 rows, 2 cards, every row attributed, `per_card_totals` pass. | `test_multi_card_statement_keeps_each_cards_identity_and_checks_its_own_charges`, `test_combined_card_liability_keeps_per_card_attribution` |
| C4 incomplete Musts recorded; waivers separate | This section, plus `docs/qa/phase-2-waiver-proposals.md` | — |
| C5 live Claude optional until AI enabled | Kept; AI-off path is fully functional (socket-guard tests) | — |
| C6 no architecture expansion / SRS reopening / CI | Kept | — |

## Incomplete (Must) — recorded explicitly (condition 4)

None of these is marked complete. A waiver proposal for each is in `docs/qa/phase-2-waiver-proposals.md`. The **owner decides** on each one.

| # | Requirement | What is missing | Blocked by |
|---|---|---|---|
| I-1 | FR-STAT-02/03 (EPF Third Schedule, EIS table, PERKESO bands below the ceiling, YA2026 tax) | Tables are not loaded. FR-INC-11 shows "not checked: rule not loaded" for these. | Official tables verified by the owner (OI-14) |
| I-2 | FR-IMP-22 ≥ 90 % routine statements with zero AI calls | Not measurable yet. 4 real documents ran with 0 AI calls, but this is 1 month per issuer. | Several months of real statements per bank |
| I-3 | FR-IMP-08d / FR-IMP-18 **real** extraction accuracy | No statement has been owner-verified yet. The C2 workflow now exists to do it. | Owner verification in the app |
| I-4 | FR-ACC-02 Maybank **AMEX** and **Mastercard** parsers | **Built 2026-11-03** from the owner's Maybank "2 Cards" statement (AMEX + Mastercard on one statement). It reads each card section separately: one combined liability, every row attributed to its card, and per-card totals checked. On the real document all checks pass (11 rows, 2 cards). Committed replica golden test. **Support claim waits for owner verification (I-3).** | Owner verification |
| I-5 | FR-ACC-02 bank support claim (`supported=True`) for Maybank savings/VISA, UOB, Alliance | Parsers reconcile on real documents; no support claim until owner-verified accuracy is 100 % | I-3 |
| I-6 | FR-IMP-05 available credit / current outstanding; FR-FX-01 printed rate | Captured only where real layouts print them; reference parsers don't | Real layouts that print them |
| I-7 | Real employer payslip parser (FR-INC-03 T1) | **Built 2026-11-03** (`payslip.mtdytd.v1`, two-column MTD/YTD layout). On the owner's real payslip, gross, total deductions and net all pass; employer contributions are recorded as such; YTD is captured. Replica plus posting tests. **Support claim waits for owner verification.** | Owner verification |
| I-8 | FR-IMP-04c with live Claude (optional per C5) | Mocked AI only | Owner enables AI + API key |

## Blocked by real samples or an API key

| Requirement | Needs |
|---|---|
| FR-ACC-02 Maybank parsers | **Built from the owner's real statements (2026-11-01)**: `maybank.savings.v1` (Maybank Islamic savings) and `maybank.card.v1` (Maybank Islamic **VISA** card). On the real documents, every applicable check passes: savings 77 rows (balance equation, debit/credit totals, running balance on every row, all 8 pages, no unread rows); card 34 rows (balance equation, debit/credit totals, no unread rows). **Accuracy is not measured until the owner verifies the drafted ground truth**, so `supported=False`. **AMEX and Mastercard: no samples yet.** **UOB** (`uob.card.v1`) and **Alliance** (`alliance.card.v1`, 2 cards on one statement, posted to one combined card account) are also built from real samples; both reconcile on the real documents with the issuer's printed splits checked; same accuracy caveat. CIMB, RHB and TNG follow as samples arrive. |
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
| FR-INC-11 statutory cross-check (warn-only) | S | **Partial (done where data allows)**: SOCSO/SKBBK above the ceiling and SKBBK participation are checked; EPF, EIS and below-ceiling SOCSO show "not checked: rule not loaded" until official tables are verified |
| FR-STAT-07 settings list of rule sets + owner update without code | S | **List done** (Settings). Updating a table without code: proposed `finsight rules import <official CSV>` once the owner has an official table to load |
| NFR-AI-05 delete source documents on demand | S | **Partial**: unposted documents can be deleted. Proposal: allow deleting a posted document's *file* while keeping its rows and provenance. |
| FR-AI-01 (Phase 2 part = extraction fallback) | M (2–5) | Phase 2 part done (mocked). Intelligence features are Phases 3–5. |

**Waivers:** W-P2-01..08 in `phase-2-waiver-proposals.md`, **approved by the owner 2026-11-02**.
