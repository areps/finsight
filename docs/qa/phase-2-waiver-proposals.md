# Finsight — Phase 2 waivers

| | |
|---|---|
| Date | 2026-11-01 |
| Status | **All eight APPROVED by the owner 2026-11-02** after the written justification. Items stay **open and tracked**; none is complete. |
| Context | Phase 2 G2 conditional approval in principle; condition 4 (owner decision 2026-11-01) |

A waiver lets Phase 2 G2 close while the item stays **open** and tracked. Nothing below is marked complete. Each waiver needs the acceptance criteria met by its target phase, or the owner reviews it again.

| ID | Item (completion matrix) | Why waive now | Acceptance criteria to close | Target |
|---|---|---|---|---|
| W-P2-01 | I-1 statutory tables (EPF Third Schedule, EIS, PERKESO below ceiling, YA2026) | Needs official tables we must not guess (OI-14). The current behaviour is safe: payslip figures are the truth, and checks say "not checked: rule not loaded" (warning only). | Each table is loaded from an official source with its effective date, source and review date (confidence [O]). `test_statutory.py` covers boundary rows. FR-INC-11 runs the cross-check on a synthetic payslip per table. | Phase 3 G2, or earlier when the owner supplies the tables |
| W-P2-02 | I-2 FR-IMP-22 ≥ 90 % zero-AI | Needs months of statements that don't exist yet | Over ≥ 3 consecutive months of routine statements from the supported banks: ≥ 90 % are processed T0–T2 with 0 runtime AI calls. Recorded in `real-samples.txt`. | Phase 4 G2 |
| W-P2-03 | I-3 real extraction accuracy | The workflow exists (C2). It now needs the owner's time. | ≥ 1 owner-verified statement per built real parser (Maybank savings, Maybank VISA, UOB, Alliance). `finsight accuracy-report` is saved as evidence. Accuracy is reported as measured, no rounding up. | Phase 3 G2 |
| W-P2-04 | I-4 Maybank AMEX / Mastercard parsers | No samples | Parser is built from a redacted sample, with a synthetic replica golden test. Every applicable check passes on the real document, and the owner has verified it (W-P2-03 rule). | When samples arrive; review at Phase 4 G2 |
| W-P2-05 | I-5 support claims | Depends on W-P2-03 | `supported=True` is set only when owner-verified accuracy is 100 % and every check passes | With W-P2-03 |
| W-P2-06 | I-6 extra printed fields (available credit, outstanding, printed FX rate) | Only matters where a real layout prints them | Every field printed on a supported layout is extracted and tested | With each real parser |
| W-P2-07 | I-7 real payslip parser | No sample | Parser and golden test; the payslip arithmetic checks pass on the real payslip; owner-verified | When a sample arrives; review at Phase 3 G2 |
| W-P2-08 | I-8 live Claude test | Optional by owner decision (C5) | One controlled synthetic document through T3 with a real key. The result is validated like a parser. Saved as `live-ai.txt` | When the owner enables AI |

Not proposed for waiver: anything that changes money correctness. The ledger invariants, reconciliation, dedupe, the AI-off path and the security baseline must pass in every `make verify`.

## Progress

- **2026-11-03 — W-P2-04 and W-P2-07: parsers built from the owner's samples.**
  - Maybank 2 Cards (AMEX + Mastercard), and the employer MTD/YTD payslip.
  - Every applicable check passes on the real documents, with 0 AI calls.
  - Both waivers stay open until the owner verifies the extracted rows in the app (the W-P2-03 rule). After that, `supported=True` may be set.

