# Real statement samples — parser validation workflow

Goal: build deterministic **T1** (PDF text) parsers for Maybank savings, Maybank AMEX and Maybank Mastercard from the owner's real statements. Then prove them on real documents **without ever committing a real document or account number**.

## Where samples live (never in git)

```
data/samples/                      ← inside data/, which .gitignore already excludes
  maybank_savings/2026-09.pdf      (+ 2026-09.truth.json once verified by the owner)
  maybank_amex/2026-09.pdf
  maybank_mastercard/2026-09.pdf
  passwords.local                  optional: "<file> <pdf password>" per line, never committed (plain text on
                                   this machine only — delete it when the samples are done)
```

`make samples-check` refuses to run if any file under `data/samples/` is tracked or staged in git. `scripts/check-secrets.sh` also scans every tracked file in each `make verify`.

## Steps

1. **Drop the PDFs** into the folders above. Two or three months per account is ideal. Include one month with fees, interest, a refund and an instalment if you have one.
2. **Inspect (local, nothing sent anywhere):** `make samples-inspect`.
   - Prints, per document: text-layer present or not, pages, which parser (if any) claims it, the layout signature and the text lines with x-positions.
   - `--redact` masks digit runs (account/card numbers, references) and lines you list in `data/samples/redact.local` (your name, address).
3. **Parser authoring.**
   - Claude reads the redacted inspection output (not the PDF) and writes `finsight/imports/parsers/maybank_<product>.py`.
   - Claude also writes a **synthetic replica** of the layout (fictional rows, same structure) as a committed golden fixture.
   - So the repo's golden tests never need your real file.
4. **Ground truth.**
   - `make samples-truth` writes `<name>.truth.json` drafts from the current extraction.
   - **You check each row against the PDF and correct it.** Only then is it ground truth; an unchecked draft is marked `"verified": false` and is not counted.
5. **Real validation run:** `make samples-check`. It reports, for each real document:
   - tier;
   - parser and layout signature;
   - every reconciliation / completeness check (pass / fail / n-a);
   - field accuracy against **owner-verified** truth;
   - runtime AI calls (must be 0).

   Output goes to `docs/qa/evidence/phase-2/real-samples.txt`, which holds counts and percentages only. No descriptions, amounts or account numbers are written.
6. **Support claim.** A real parser is marked `supported = True` only when **both** pass:
   - its synthetic golden tests;
   - `make samples-check` on the owner's real samples: every applicable check passes, and the verified truth matches 100%.

   The completion matrix then moves FR-ACC-02 for that product to *Done (real)*.
7. **Import for real.** Upload the same statements through the app (`/imports`), review, post. Duplicates and overlaps are handled per row (design §4.3). `finsight check` must stay clean.

## Reporting rules (owner condition 9)

| Evidence | Where | Counts as |
|---|---|---|
| Synthetic accuracy | `extraction-accuracy.txt` | pipeline proof only, never bank support |
| Real parser accuracy | `real-samples.txt` | bank support (with owner-verified truth) |
| Mocked AI | `pytest` (stub provider) | logic of the T3 path only |
| Live Claude API | `live-ai.txt` (only when a key is configured, controlled synthetic document) | real T3 integration |
| Missing samples | `real-samples.txt` says **NOT RUN — no samples** | never PASS |
