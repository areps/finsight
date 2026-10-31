# ADR-0002 — Ledger representation, money type, DB-enforced invariants

- **Status:** Proposed
- **Context:** Financial correctness is priority #1 (SRS §1.4). Wrong money must be impossible to store, not just unlikely.
- **Decision:**
  - `journal` + `posting` with a single signed `amount numeric(18,2)` (debit +, credit −).
  - Python `Decimal`. JSON money as strings. Floats rejected at the API boundary.
  - PostgreSQL enforces: a deferred constraint trigger for Σ = 0 and ≥ 2 lines per journal (INV-01); triggers rejecting UPDATE/DELETE on journals and postings (INV-08); leaf-only postings; fund tags only on liquid accounts; fund movements netting to 0 per account.
  - The app DB role has only SELECT/INSERT on ledger tables.
  - Balances are computed with SUM queries. A cache is added only if NFR-PERF requires it, and it would be derived and rebuildable.
- **Consequences:** Bugs in Python can't persist an unbalanced or mutated ledger. Corrections are always new journals (reversal/reclassification), which matches AQ-02/INV-09. Slight write overhead from triggers is acceptable at personal scale.
