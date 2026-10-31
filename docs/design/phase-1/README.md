# Finsight — Phase 1 Detailed Design (G1 package)

| | |
|---|---|
| Status | **G1 APPROVED 2026-10-31** (revision 1.1 + final clarifications on 9200 presentation, EPF evidence, controlled correction). Phase 1 implementation authorised. |
| Baseline | SRS v0.5 (G0 approved 2026-10-31), SDLC v0.4, domain reference v0.3, AQ-01..06 accepted |
| Date | 2026-10-31 |

## 1. Package contents

| Deliverable | File |
|---|---|
| Architecture | [`docs/architecture.md`](../../architecture.md) + ADRs [`docs/adr/0001–0006`](../../adr/) |
| Chart of accounts, journal templates, fund/suspense rules, card balance model, report definitions, invariants | [`docs/accounting-model.md`](../../accounting-model.md) |
| Database schema | [`database-schema.md`](database-schema.md) |
| API design | [`api.md`](api.md) |
| UI screen structure | [`ui-screens.md`](ui-screens.md) |
| Test plan | [`docs/qa/phase-1-test-plan.md`](../../qa/phase-1-test-plan.md) |
| Commitments & discovery (cross-phase) | [`docs/design/commitments.md`](../commitments.md) |
| Executable accounting verification | [`verification/worked_examples.py`](verification/worked_examples.py) → [`worked_examples.out.txt`](verification/worked_examples.out.txt) (S1–S8, all assertions pass) |

## 2. Phase 1 scope (from SRS §5)

| Group | Requirements |
|---|---|
| Brand | FR-BRAND-01..04 |
| Password gate & security baseline | FR-AUTH-01..07, FR-AUTH-11, NFR-SEC-01..04/07/08 |
| Onboarding | FR-ONB-01, 03, 04, 06 (FR-ONB-02 steps for Phase 1 modules only) |
| Accounts | FR-ACC-01, 05 |
| Ledger | FR-LED-01..08 (incl. suspense class, FR-LED-04) |
| Transactions | FR-TXN-01, 02, 06; FR-CC-01, 02 |
| Income | FR-INC-01, 02, 20 (worker status/SKBBK participation captured), EPF posting per AQ-01 (manual breakdown) |
| Periods | FR-PER-01, 02, 04 |
| Runtime | NFR-DEP-01/02/04, NFR-TECH-01..06 |
| Added by CRs | CR-001 FR-CC-15/16/17 · CR-002 FR-PASS-01..11, FR-SHARE-01..05/08 (manual) · CR-003 FR-LOAN-16/17/18 · CR-005 FR-COM-01/03/04/23/24 (manual) · CR-006 FR-SPEND-10 (capture) · CR-007 FR-LED-10/12 · CR-008 FR-LED-11, FR-INC-21..23 |

## 3. How the four focus areas are handled

| Focus | Design answer | Where |
|---|---|---|
| **1. Double-entry ledger and unresolved-ownership suspense** | DB-enforced balanced, immutable journals (deferred trigger + no UPDATE/DELETE). Unresolved money stays in the real bank account with an `unresolved` fund tag; the offset sits in **9100 Unresolved ownership** (neither income nor liability). Classification = a same-account net-zero retag + suspense clearance, so the bank balance and statement match never move. Net worth is flagged **provisional** with an explicit range. | accounting-model §3, §4 T08–T10; ADR-0002/0003; AT-130, AT-124, AT-152, INV-09a |
| **2. Separate card figures** | Ledger current outstanding · issuer-reported outstanding (dated) · statement balance · minimum due · remaining due · remaining minimum due · planned repayments · (Phase 4) estimated minimum. Each is stored or derived separately, shown in its own labelled tile, and never substituted for another. Planned payments live outside the ledger. | accounting-model §5; schema §7; api "Credit cards"; ui `/cards`; P1-09/10 |
| **3. No double counting** | Construction-level guards: spending reads only expense accounts; reload, repayment, transfer and reimbursement templates have no expense/income lines; salary is unique per (source, period) with a payslip-after-deposit **non-cash** reclassification; loan principal goes to the liability; employer EPF is excluded; fund tags stop set-aside money being counted as spendable. Property tests prove INV-03/04/06/07/09. | accounting-model §6 table; test plan §3 |
| **4. Modular and maintainable** | Modular monolith; one writer of journals (`ledger.service`); pure `rules.py` for all money logic; import-linter boundary contracts; per-module README; no broker/worker until Phase 2; typed client generated from OpenAPI. | architecture §3; ADR-0001/0004/0005 |

## 4. Change requests

| CR | Decision |
|---|---|
| CR-001 manual card tracking in Ph 1 | **Approved** by owner |
| CR-002 manual set-aside / reimbursement flows in Ph 1 | **Approved** by owner |
| CR-003 … CR-008 | **Approved at G1** |

## 4a. Design-review resolution register (review of 2026-10-31)

Status key: **C** = already covered · **P** = partially covered, now completed · **M** = missing, now added · **F** = my design was wrong, now fixed.

| Item | Finding | Status | Resolution | Where |
|---|---|---|---|---|
| B1 | Keep the modular monolith; no needless abstraction | C | Unchanged. The only new module is `commitments` (no ledger write access). | architecture §3 |
| B2 | Formal suspense verification, reporting, partial classification | P | 9-property proof table; balance-sheet section; NW range formula covering 9100 **and** 9200; partial classification; spending before classifying | accounting-model §3.1–3.4; S2, S2X |
| B3 | Unknown loan split must not reduce principal | **F** | Withdrawn the "split pending → principal" default. New **9200 payments awaiting allocation**, T14a/T14b, accrued interest/profit leaf, distinct loan figures, INV-12 (CR-003) | accounting-model T14–T14b; S3 |
| B4 | EPF duplication, advances, adjustments | P | T18 advance recovery, T19 revisions, **T20 official EPF reconciliation** (compare, post explained items only) | S4 |
| B5 | INV-09 too broad | **F** | Split into 09a (classification), 09b (reconciled cash), 09c (legitimate reversal) + `posting_evidence` (CR-008) | accounting-model §7; S5 |
| B6 | Gross RM60 lost | **F** | Event `gross_amount` + `event_portion` + `reimbursement_settlement`; gross merchant reports read events, not expense postings (CR-006) | schema §5; S1, S7 |
| C1–C10 | Automatic commitment discovery | M | Full design: data model, deterministic 10-step engine, habits vs commitments, lifecycle monitors, cash-flow timing rules R1–R8, phase split (CR-004/005) | commitments.md; S6 |
| D | Schema future-proofing, event↔journal flexibility | P | `event_journal_link`, `reported_figure`, card allocation/components/revisions, loan sub-ledger ref, migration strategy (CR-007) | schema §10–11 |
| E | Approachable UX | P | Glossary, Loans, Someone still owes me, Commitments & Subscriptions, three separate monthly totals | ui-screens |
| F | Phases | C/P | Adopted your split: manual commitments Ph 1; discovery Ph 3; contracts Ph 4; forecasts Ph 5 | SRS §5 |
| G | Tests | M | AT-137..169 (your 20 + 13 to close coverage gaps: transfers, card float, annual subs, multi-instalment, TikTok/SPayLater tokens, SLoan, PTPTN, allocation, revisions, advances, INV-10) | SRS §4, test plan §2a |

**Disagreements: none that change your intent.** Two clarifications:
1. *"Third-party funds are not treated as personal assets" (B2 #4).* The cash **is** on the balance sheet as an asset, because it's really in your bank (B2 #6 requires that). It's offset by the 2400 liability, so it never counts in net worth, spendable cash or "my money". Removing it from assets would break the bank-statement match.
2. *Card "payment allocation" (CR-001).* Finsight allocates repayments to **statement cycles**. How the bank splits a payment across item types (cash advance first, per BNM PD 13.4) is taken from statements from Phase 2 onward and is never simulated, so Finsight never claims an allocation the bank didn't make.

## 5. Explicitly not in Phase 1
Document upload/import, parsers/OCR, Claude, statutory rules engine, payslip extraction, matching engine, loans/BNPL/EPP modules, forecasting, budgets, insights, AI analyst, export, PWA.

## 6. G1 approval checklist (revision 1.1)

- [x] Architecture and ADR-0001…0006 accepted (unchanged; `commitments` module added without ledger write access)
- [x] Chart of accounts accepted (adds 23x1 accrued interest/profit, 4330 EPF dividends, **9200 payments awaiting allocation**)
- [x] Journal templates accepted, incl. new T08b, partial T09, **T14a/T14b**, T18, T19, T20
- [x] Suspense reporting and provisional net-worth range (accounting-model §3.1–3.4) accepted
- [x] Credit card model with cycle allocation, components, history, reported figures accepted
- [x] Gross vs personal spending event model (CR-006) accepted
- [x] Refined invariants INV-09a/b/c, INV-10, INV-11, INV-12 accepted
- [x] Database schema rev 1.1 and migration strategy accepted
- [x] API rev 1.1 accepted (incl. Ph 1 manual commitments; Ph 3 discovery contracts reserved)
- [x] UI rev 1.1 accepted (Loans, Someone still owes me, Commitments & Subscriptions, three monthly totals)
- [x] Commitment discovery design (commitments.md) accepted for Ph 3–5, with Ph 1 manual subset
- [x] Test plan rev 1.1 and the executable verification S1–S8 accepted as the numerical specification
- [x] CR-003 ☑ accept · CR-004 ☑ · CR-005 ☑ · CR-006 ☑ · CR-007 ☑ · CR-008 ☑

Decision: ☑ **GO** — recorded 2026-10-31 by the owner, after confirmation of: (1) 9200 loan presentation, (2) EPF differences posted only with evidence/confirmation, (3) INV-09b controlled correction workflow.
