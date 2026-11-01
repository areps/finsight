# Phase 3 design note — spending, cash flow, relationship matching, commitment discovery

Status: **implemented under owner-authorised gate waiver 2026-11-01** (no separate G1 approval round). This is not a
gate approval: Phase 1 G3 owner acceptance is still pending and nothing here records any approval.

## Decisions
- Three new modules, each `models / service / router`: `spending` (merchant rules, spending views, cash flow),
  `relationships` (matching), `discovery` (commitment candidates). Migration `0101` (additive, grants to `finsight_app`).
- **No module writes journals except through `ledger.service`.** Matching confirmations either call an existing domain
  service (`funds.classify`, `imports.decide`) or post a *non-cash reclassification* (journal kind `reclassification`,
  which the ledger already forbids from touching cash, INV-09a). Statement-reconciled cash is never reversed or edited (INV-09b).
- Commitments, candidates and suggestions are metadata only (INV-10). Candidates never confirm themselves.
- Reports read the ledger/events: category totals from postings, gross merchant spending from events + portions (INV-11).
  Every bridge figure is shown with its check; any difference is shown, never plugged.
- AI is not used at runtime anywhere in Phase 3 (deterministic engines only); no AI hook was added.

## Data model (migration 0101)
`merchant_rule` (owner-confirmed merchant key → category) · `match_group` + `match_item` (suggestion / confirmed /
rejected relationship, evidence JSON, rule code + version, totals and unmatched difference) · `commitment_candidate`
+ `commitment_evidence` (fingerprint-unique, rule code/version, evidence rows with event / posting / statement line) ·
`pattern_suppression` · `spending_habit`. Matching windows/tolerances live in `app_setting` under `match.*`.

## How it works
1. **Categorisation (FR-TXN-04/05, FR-SPEND-01..05).** `merchant_key()` normalises descriptions ("NETFLIX.COM 866-579 SG"
   → `netflix`). Only the owner's confirmed rules are applied; a built-in hint is shown as a suggestion. Rules are learned
   when the owner sets a category (`POST /spending/transactions/{id}/category`) or posts an import row with a category.
   `imports/proposals.py` proposes the rule's category for new spend rows ("You confirmed Zus Coffee as Coffee"). `GET
   /spending/transactions/{id}/explain` gives plain-language reasons, including confirmed links.
2. **Monthly spending (FR-SPEND-07/09/10, FR-SAV-02).** `GET /spending/month`: gross (events), bridge to net personal
   (other people's share, on-behalf, refunds), categories (postings), essential/discretionary default grouping with
   per-posting tag override, card-funded share, top merchants, "moved, not spent" (transfers, reloads, set-asides),
   month-vs-month with like-for-like handling of a month in progress. No causal or emotional wording (FR-SPEND-08).
3. **Cash flow (FR-CF-01..06).** `GET /cash-flow`: opening + categorised flows = closing over liquid accounts; each
   journal's *net* liquid movement is one flow so reloads/transfers cancel; reimbursements and pass-through are separate;
   statement closing balances are compared and differences shown; a separate personal-economic view. Calendar month or
   salary cycle (FR-PER).
4. **Matching (FR-MATCH, FR-SHARE, FR-PASS-03, FR-INC-16).** Candidate types: own-account transfer, card→eWallet reload,
   card repayment, reimbursement (1 receipt → many open shares, partial), refund↔purchase, salary deposit↔payslip (staged
   statement rows), pass-through in≠out. **A pair needs at least one corroborating signal beyond amount, date and
   ownership** (account named, transfer wording, person named, same merchant, prior confirmation) — AT-09. Confirm /
   reject; rejected fingerprints are never re-raised; confirmed own-account links are excluded from gross spending in every
   report (`excluded_event_ids`). `GET /matching/unmatched` powers the Unmatched Money Review screen. Payday is detected
   from ≥3 salary deposits and only *suggested*.
5. **Discovery (FR-COM).** `discovery.run()` (after every statement post, in a savepoint, and on demand): collect charges
   (spend / shared purchase / loan payment; transfers, reloads, repayments excluded) → match existing commitments first
   (unique strong match auto-links, visible and reversible) → single-transaction detectors (`INST_REF`, `PROVIDER_TOKEN`,
   `BILLER_CODE`, `KNOWN_SUB`) → `RECUR` (cadence bands, amount profile) → classify (habit vs commitment; marketplaces
   alone never) → monitors (price change → proposed version; completion n=N; missed charge only with complete statement
   coverage else occurrence `data_gap`). All rule codes carry a version.

## Risks / limits
- Matching confirm covers: own transfer / card reload / card repayment (neutralising reclass), reimbursement, refund,
  salary-row link. Pass-through is detect-only (decided in Money set aside). Not done: EPP-conversion↔original, salary
  advance↔adjustment, many-to-one transfers, split / "mark as" actions inside the matching screen, billing-date drift.
- Salary↔deposit for a deposit *already posted* as other income needs the correction workflow (not automated here).
- Essential/discretionary is a default grouping, not a judgement; custom categories and subcategories (FR-SPEND-02) are not built.
- Discovery looks at posted events only (not unposted staged rows).
