# Finsight — Phase 5c report: Ask Your Money

| | |
|---|---|
| Design | `docs/design/phase-5c/README.md`. G1 approved with changes by the owner on 2026-11-06: openpyxl yes; consent per conversation and per document, revocable, renewed when the scope grows; descriptions only on consent, identifiers removed; attachments analysis-only and deleted with the conversation unless imported. |
| Commit | `6d68bda` (feature) + fixes `5f851de`, `41df3cb`, `5fbac0d`; migration 0601 |
| Verification | `make verify` on `5fbac0d`: **all checks passed**. 320 backend tests (Hypothesis at 100); UAT **55/55** (incl. UAT-P5C-01..03); money modules **95%** (gate ≥95%, `assistant/` included); all backend 90%. Evidence: `docs/qa/evidence/phase-5c/`. |
| Owner G2 conditions | (1) consent: outbound request carries only what is authorised; earlier answers are not resent after revocation; (2) facts tied to the cited record **and field**; (3) C-45-1 / W-P2-08 stays open. Fixed in `495756f`. |
| Re-verification | `make verify` on `495756f` (2026-11-09): **all checks passed**. 323 backend tests; UAT **55/55**; money **95%**. Evidence: `docs/qa/evidence/phase-5c/`. |
| Gates | **G2 conditionally closed by the owner** (approval with changes; conditions 1–2 met with tests, condition 3 open). 5a/5b/5c **G3 not recorded**. |

## What was built

**`/ask` page: "Ask your money"**
- Conversations.
- A "What Claude may see" consent panel: six scopes, a descriptions switch, and Revoke.
- Documents panel: attach, two consent ticks per document, Import, Remove.
- Answer cards: **From your records (Finsight)** · **Finsight estimates** · **From your documents (not verified)** · **Claude's interpretation** · **Not checked by Finsight** · Suggestions · "What was shared".

**Fact tools** (read-only, run the existing services) answer only within the consented scope:
- position, spending, forecast, check_afford, debts, budgets, review, transactions.
- A tool outside the scope returns "needs permission". The UI then shows "Claude asked for X — tick to allow".

**Attachments**
- File types: PDF (including password-protected), CSV, Excel `.xlsx` (every sheet; openpyxl values only, so no macros, formulas or external links), PNG and JPEG.
- Analysed on this machine by the existing extraction:
  - parsers and validation;
  - OCR for scans and photos;
  - a comparison with the ledger ("document says RM X; Finsight records RM Y").
- Claude reads them by part:
  - summary, rows and sheets need *figures* consent;
  - page text and page images need *content* consent.

**Answers are checked**
- Every RM figure in a fact, estimate or document finding must appear in the source it cites (the tool result or the document). If it doesn't, it moves to "Not checked by Finsight".
- Claude's arithmetic is never shown as a fact.

**Proposals only**
- No tool deletes, edits, posts or pays. Unknown tool names are refused and logged.
- Suggested changes become CR-009 drafts that you confirm.
- **Import into my records** is your own action. It goes through the normal import → review → post flow, with sha and row de-duplication. A file already in your records is linked, never imported twice. Spreadsheets can be analysed but not imported.

**Privacy**
- Document text is wrapped as untrusted.
- Card and account numbers, keys and hashes are removed from data. Ordinary words such as "Secret Recipe" stay.
- Your messages keep the full secret filter.
- Passwords for protected PDFs are never stored.
- Deleting a conversation removes its analysis-only files, its rows and its share log.
- The same monthly AI cap applies, checked before every call.
- AI off: no call is made, and attachments are still read locally.

## Owner requirements → tests (`tests/test_ask.py`, mocked AI)

| Requirement | Test |
|---|---|
| AI off: no calls; local analysis still works | `test_ai_off_no_calls_but_local_analysis_still_works` |
| No consent: nothing financial sent. Then consent, then revocation | `test_without_consent_no_figures_are_sent_and_permission_is_requested` |
| Scope expansion needs renewed consent; descriptions only with consent; card number removed | `test_scope_expansion_needs_renewed_consent_and_descriptions_are_controlled` |
| Incorrect calculation never shown as a fact | `test_a_figure_not_in_the_cited_source_is_never_shown_as_a_fact` |
| Document consent; findings only from the document; content consent separate | `test_document_needs_consent_and_findings_must_come_from_it` |
| Misleading documents flagged / compared, never merged | `test_misleading_documents_are_flagged_and_compared_never_merged` |
| Prompt injection and unauthorised actions | `test_instructions_inside_a_document_cannot_change_anything` |
| Duplicate attachments / imports | `test_duplicate_attachments_and_imports_are_recognised` |
| Import is the owner's action, via the normal flow | `test_import_is_the_owners_action_and_uses_the_normal_flow` |
| Excel: all sheets, values only, formulas not run | `test_excel_reads_values_from_every_sheet_and_never_runs_formulas` |
| Deletion: analysis copies removed, imports kept | `test_deleting_the_conversation_removes_analysis_copies_but_keeps_imports` |
| Images and multi-document follow-ups | `test_images_and_follow_ups_across_documents` |
| Shared cap; refused before sending | `test_cap_counts_ask_tokens_and_refuses_before_sending` |
| Every fact tool reads Finsight services | `test_every_fact_tool_reads_finsight_services_within_scope` |
| Document parts, errors, password-protected PDFs, loop limits | `test_document_parts_rows_sheets_pages_and_errors`, `test_plain_text_reply_and_runaway_loops_end_safely` |
| API, auth | `test_ask_api_requires_session_and_runs_end_to_end` |
| Browser | UAT-P5C-01..03 (offline scripted provider on the local UAT stack) |

## Owner G2 conditions → evidence

| Condition | Test (`tests/test_ask.py`) | What it proves |
|---|---|---|
| 1. Only authorised data goes out; no resend after revocation | `test_after_revocation_earlier_figures_are_not_resent_through_history` | Inspects the **full** provider input (system + every message). After revoking, the earlier answer quoting RM5,000.00 is replaced by a "withheld" placeholder. Re-granting restores it. |
| | `test_after_document_consent_is_withdrawn_its_content_is_not_resent` | After document consent is withdrawn, its figures (RM777.77), its text and its **file name** are absent from the next request. File names are never sent for unconsented documents. |
| 2. Fact ↔ record + field, not any matching amount | `test_a_fact_is_tied_to_its_own_record_and_field_not_any_matching_amount` | Two RM12.00 transactions (coffee, parking). "Parking cost RM12.00" citing the coffee row is rejected. The parking row is kept. Claude's own sum RM24.00 is rejected even with both fields cited. A missing field, or a field that doesn't exist, is rejected. |
| 3. Live AI | — | **Open** (C-45-1 / W-P2-08): every test above uses a scripted provider. |

## Defects found during the build (fixed)

1. **The secret filter removed merchant names.** Words like "secret", "pin" and "tac" made it drop the next word, so "Secret Recipe" became "Secret [removed]". Data now uses an identifier-only filter; your typed messages keep the full one.
2. **Stale data after switching a view (app-wide).** When the Spending month, Reviews period or Forecast mode changed, an older request could finish last and overwrite the screen with the previous selection's figures. Now only the latest request updates the screen (`lib/api.ts`). Found because UAT-P3-02 failed twice under load.
3. **Model / migration drift.** The attachment ref unique constraint wasn't declared on the model; the migration check caught it.

**Verify runs that failed for reasons outside the code:**
- `pnpm audit` couldn't reach npm while the internet was down. Re-run once online: pass.
- Machine load average reached 18 during one run.

## Limits (honest)

- **Live Claude: not tested.** All tests use a scripted provider. The real tool loop and image reading need your API key and AI switched on. This is C-45-1 / W-P2-08, still outstanding.
- **Number check:** it compares figures. It can't judge whether a sentence's *meaning* is correct; that is why the interpretation is always labelled as Claude's.
- **Spreadsheets are analysis-only:** no import path (export to CSV/PDF to import).
- **Protected PDFs:** text and figures only. No page images, because a decrypted copy isn't kept.
- **Drafts** created from an Ask answer are confirmed in the Assistant screen.
