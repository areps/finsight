# Phase 5d — FROZEN (owner, 2026-11-09)

The owner approved the reduced 5d scope on 2026-11-07, then **froze Phase 5d on 2026-11-09** in favour of RC1. Nothing here is implemented.

| Item | Status |
|---|---|
| FR-LED-09 as-of view (5d-1) | Backlog. Approved decisions kept: show effective date vs recorded date; restatements visible. |
| FR-DATA-05 export / restore (5d-2) | Backlog. Approved decisions kept: restore into an empty DB only (atomic, manifest-validated); new credentials via `finsight set-password`; documents opt-in ("complete backup"); no secrets exported. RC1 uses the existing `pg_dump` backup instead. |
| FR-TAX-01 relief tracker, FR-TAX-02 zakat module, FR-TAX-03 annual estimate | **Owner-excluded** (2026-11-07: the owner uses another app). Not implemented, not completed. Payslip PCB, zakat and statutory deductions are unchanged. |
