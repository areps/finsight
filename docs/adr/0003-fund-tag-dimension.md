# ADR-0003 — Fund tags for earmarks, third-party money and unresolved ownership

- **Status:** Proposed
- **Context:** AQ-06 and BR-EAR-01..04: money physically in a bank account can be free, owned-earmarked, held for someone else, or of unresolved ownership. The bank ledger balance must still equal the statement (INV-09). Moving such money into separate ledger accounts would break that.
- **Decision:** Add an optional `fund_id` dimension on postings to liquid accounts, and on the fund's own offset account (2400/9100), so cash set aside can always be checked against what's owed or unresolved (rule F3).
  - Fund kinds: `owned_earmark`, `held_for_others` (offset: 2400 liability), `unresolved` (offset: 9100 suspense, which is neither income nor liability), `reserved` (Phase 4).
  - Retagging is a same-account, net-zero "fund movement" journal.
  - Spendable cash = liquid balances in the free fund.
  - Net worth = assets − liabilities, flagged provisional while 9100 ≠ 0.
- **Alternatives rejected:**
  - Separate sub-accounts per earmark: breaks statement reconciliation.
  - Memo-only allocations outside the ledger: not auditable, and can drift from the ledger.
  - Treating unresolved money as a liability: invents an obligation, which the user rejected.
- **Consequences:** One extra column plus rules F1–F5. Every report must state which funds it includes. Statement matching ignores fund movements.
