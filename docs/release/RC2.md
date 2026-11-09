# Finsight RC2 (1.0.0-rc.2): release notes

| | |
|---|---|
| Release | tag **`v1.0.0-rc2`** on **`f06f4f5`** (verified commit) |
| Base | RC1, `docs/release/RC1.md`. Everything there still applies: start/stop, backup/restore, security, scope. |
| Change | **One AI assistant page** (owner request 2026-11-09). Ask your money and the CR-009 Assistant are combined. |
| Gates | Unchanged. **No G3 recorded** for P3/4, 5a, 5b or 5c. Acceptance uses `docs/qa/rc1-acceptance-checklist.md` (updated for RC2, section F). |

## What changed

- **Sidebar:** one **AI assistant** entry.
- **Asking and recording in one conversation:**
  - Questions use the consent ticks, exactly as before.
  - Record requests become **draft cards** under the answer that made them, using the CR-009 preview, **Confirm** / **Discard**, and **Confirm all** for complete setup cards.
  - Saving happens only through your Confirm, on the same confirm path as before.
- **What drafting sends:** the CR-009 minimum (account names, kinds, last 4 digits). Never balances. A draft isn't a disclosure of records, so it doesn't appear in "What was shared".
- **Earlier conversations:** `/assistant` keeps earlier setup conversations, linked from the AI page.
- **Wording:** "Claude" became "AI" on the page, because your configured model may not be Claude.

## Verification on `f06f4f5`

`make verify` (evidence `docs/qa/evidence/rc2/`): **all checks passed.**

| Check | Result |
|---|---|
| Backend tests and properties | **332 passed.** The 7 live-AI tests are skipped by design; they run with `make live-ai-check`. |
| UAT | **56/56**, including the new UAT-P5C-04: a draft is made in the conversation and saved only on Confirm. |
| Coverage | Money modules **95%**. |
| Lint, type check, build, OCR, extraction accuracy, migrations, S1–S8, bandit, pip-audit, pnpm audit, secrets scan | PASS |

**Live AI** (`make live-ai-check` on `f06f4f5`'s code): **7/7 passed** on rootsys.cloud · glm-5.3, synthetic data only. The new L9 test: the real model drafted the requested wallet as a card, and nothing was saved. Evidence: `docs/qa/evidence/rc1/live-ai-calls.jsonl`.

## Release-blocking defects

None known.
