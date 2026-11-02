# Phase 4.5 — CR-009 AI setup & entry assistant: design note (G1)

| | |
|---|---|
| CR | CR-009, **approved by the owner 2026-11-02**: build now; scope = setup **and** manual transactions |
| Status | **G1 APPROVED by the owner 2026-11-02** with mandatory safeguards (below); implemented the same day. |
| Baseline | SRS v0.6 + change register; Phases 1–4 merged (`d8f97a6`); AI rules NFR-AI-01..04, FR-AI-05 |

## 1. What it is

A chat page, `/assistant`, where the owner types plain language. For example:
- "I have a Maybank savings account ending 1234, opened with RM4,200 on 1 Oct, and a UOB card with a RM8,000 limit, statement on the 25th".
- "paid RM12 ZUS on AMEX yesterday".

Claude turns this into **draft proposals**. Each draft appears as a card that the owner can **Confirm**, **Edit** or **Discard**. Nothing is saved until the owner confirms that card.

## 2. Principles (unchanged project rules applied to chat)

| Rule | How |
|---|---|
| LLM never posts or computes balances | Claude can only call **draft tools**, which write a `chat_proposal` row and nothing else. Confirming runs the **same domain service** the manual form uses (`accounts.create_account`, `tx.spend`, `tx.ewallet_reload`, …), so every Phase 1–4 rule and invariant applies. |
| Deterministic first | Amounts, dates and accounts are validated by Pydantic schemas on the server. A field Claude is unsure of is `null`, and the card asks the owner to fill it. Nothing is guessed (FR-AI-05). |
| AI off = zero calls | It uses the existing single gate `ai_allowed()` / `_provider()`. With AI off, the page explains that the assistant needs AI and links to Settings, and no client is ever constructed (AT-78 extended). |
| Explicit confirmation | One click per proposal. "Confirm all" is offered only for setup proposals, never for transactions. Confirm is idempotent (proposal id plus `Idempotency-Key`). |
| Explainability | Every card shows what will be created, the **effect preview** (accounts that change and by how much; spending yes/no), and *why* Claude proposed it, quoting the owner's words. |
| Correctness of meaning | A transaction draft must choose an **economic action** from a fixed list (spend, refund, transfer, eWallet reload, card repayment, loan repayment, shared purchase, reimbursement received, money from unknown source, other income). Card → TNG becomes an eWallet reload (expense 0), never spending. When the action is unclear, Claude must ask instead of picking. |
| Unverified until a statement agrees | Assistant-entered transactions are `unverified_manual`, exactly like manual entry. Statement import later attaches to them or flags the difference (existing matching/replace workflow). |

## 3. Scope

**Setup proposals:**
- bank, card, eWallet and cash accounts (including card limit, statement day and due day);
- loans and financing (terms as the owner states them; unknowns stay null);
- BNPL plans;
- instalment plans;
- income sources (employer, payday, deposit account, worker status);
- commitments;
- matching settings.

**Transaction proposals:** the actions listed in §2, posted as manual entries.

**Read-only context for Claude:**
- account nicknames, kinds, last-4 digits and IDs (so it can say "your AMEX");
- category names;
- today's date.

Claude never sees balances, statements, payslips, other transaction history, or anything from documents (data minimisation).

**Out of scope for 4.5 (Phase 5):** answering questions about the owner's money, insights, editing or deleting existing entries (corrections stay in the normal UI), importing documents via chat, and voice.

## 4. Flow

1. The owner sends a message.
2. The server builds the request: system prompt (rules, tool schemas, today, read-only context) plus the conversation so far, capped at the last 20 turns.
3. Claude replies with text and/or **tool calls**. Each tool call is validated against its schema.
   - Valid: stored as a `chat_proposal` with status `draft`.
   - Invalid: returned to Claude as a tool error once, so it can ask the owner. Never auto-fixed.
4. The UI renders the text and the proposal cards. For each draft, the **effect preview** is computed deterministically. The real domain service runs inside a database SAVEPOINT that is always rolled back, so the preview equals what Confirm will do.
5. **Confirm:**
   - re-validates the draft, including any owner edits;
   - calls the domain service with `source='assistant'`;
   - stores the created object's ID;
   - writes an audit row.
   - On failure, the service's own error message is shown on the card. Nothing is half-done, because each confirm is a single DB transaction.
6. **Duplicate guard:** before Confirm, the server looks for an existing entry with the same account, amount and a date within 3 days. If one exists, the card warns "looks like you already entered this on …" and the owner must tick "this is a separate one". This is the same idea as the Phase 2 duplicate override.

## 5. Data model (migration 0301, additive)

- `chat_session`: id, created_at, title.
- `chat_message`: id, session_id, role (`owner` / `assistant`), text, tokens_in, tokens_out, model, created_at.
- `chat_proposal`:
  - id, session_id, message_id;
  - kind: `account` | `card` | `loan` | `bnpl` | `instalment` | `income_source` | `commitment` | `setting` | `transaction`;
  - action (for transactions);
  - payload (validated JSON);
  - status: `draft` | `confirmed` | `discarded` | `failed`;
  - created_ref (ID of the created object);
  - error, confirmed_at, idempotency_key.
- AI usage: `usage_this_month()` sums **import jobs and chat messages** together. One monthly cap covers both. When the cap is reached, the assistant stops and says why (NFR-AI-03).
- Retention: messages can be deleted by the owner, per session. Proposals stay as an audit of what created which object; their text payload is kept, but the message text can be wiped.

## 6. API

All routes require a session and CSRF:

- `POST /assistant/sessions`
- `GET /assistant/sessions/{id}`
- `POST /assistant/sessions/{id}/messages`
- `PATCH /assistant/proposals/{id}` — owner edits; re-validated
- `POST /assistant/proposals/{id}/confirm`
- `POST /assistant/proposals/{id}/discard`
- `DELETE /assistant/sessions/{id}`

**Model:** `FINSIGHT_AI_CHAT_MODEL`, default Sonnet, shown in Settings beside the extraction model (NFR-AI-02).

**Logging:** routine logs record only IDs, token counts and outcomes. Message text and payloads are never logged.

## 7. Safety specifics

- **Prompt injection:** the only untrusted text is the owner's own message. Claude's output can only become a *draft*, and drafts carry no authority, so a crafted message can at worst produce a draft the owner sees and can discard.
- **Money fields:** Decimal strings with at most 2 decimal places, greater than 0. Dates must be explicit ISO values. The server resolves "yesterday" against `today()` and shows the result on the card.
- **Never invent:** no interest or profit rates, statutory figures, card minimums or loan schedules unless the owner stated them. These stay `null`, labelled "you didn't say".
- **No account creation by implication:** "paid on my Hong Leong card" when no such card exists gives two linked cards: *create card* and the transaction. The transaction can only be confirmed after the card is.

## 8. Tests (all tagged; `make verify` must pass)

- **Scripted mock provider** that returns fixed tool calls, covering:
  - each proposal kind confirmed end to end through the real services;
  - the canonical scenarios via chat: card→TNG reload gives expense 0; card repayment gives no new expense; ZUS 60 / 48 shared gives personal 12; BNPL paid by card gives no double expense.
- **Invalid output:** a bad amount, an unknown action, or a missing account each give an error card or a question. Nothing is saved.
- **Behaviour guarantees:**
  - Confirm is idempotent.
  - Discard saves nothing.
  - The duplicate guard warns.
  - A transaction that depends on an unconfirmed card is blocked.
- **Property test:** any random sequence of confirm/discard over generated drafts keeps INV-01/03/06. The ledger only changes via confirmed drafts.
- **AI off:** a socket guard proves zero calls; the page shows it is disabled; the cap blocks calls.
- **Preview:** the preview equals the outcome after confirm (SAVEPOINT rollback leaves the database unchanged).
- **UAT** (`phase45.uat.spec.ts`, mocked provider on the UAT server): the owner types a sentence, a card appears, Confirm, and the account or transaction exists.
- **Live test (optional):** when the owner adds a key and turns AI on, one controlled synthetic conversation is run and saved as `live-ai.txt`. This also closes **W-P2-08**.

## 9. Risks

| Risk | Mitigation |
|---|---|
| Claude picks the wrong economic action | Fixed action list; ask when unclear; effect preview shows "spending: RM0 / RM12" before Confirm |
| Double entry vs later statement import | `unverified_manual` + existing statement matching / replace (INV-09c) + duplicate guard |
| Cost | Shared monthly cap, context capped at 20 turns, short read-only context |
| Can't be used without AI | Stated in the UI; every manual form stays the primary path |

## 10. Owner G1 decisions (2026-11-02)

1. **Read-only questions: no.** Balance queries, analytics and advice are deferred to Phase 5.
2. **Confirm all: yes, but only for setup cards that are complete, validated and independent.**
   - Never for transactions, uncertain amounts, missing opening balances, or cards with dependencies or conflicts.
   - BNPL plans are also excluded, because they move money.
3. **Retention:** conversations are kept until the owner deletes them. Passwords, API keys, PINs, hashes and full card/account numbers are never persisted; they are scrubbed before storing or sending.
4. **Model:** Sonnet by default (`FINSIGHT_AI_CHAT_MODEL`), configurable.

Mandatory safeguards, and where each is implemented:
- **Drafts only:** `assistant/service.py`.
- **Strict versioned schemas:** `assistant/schemas.py`, v1.
- **Domain services only.**
- **Idempotent, concurrency-safe confirm:** row lock, unique `chat_confirmation.proposal_id`, Idempotency-Key.
- **Revalidation at confirm.**
- **Decimal MYR, nothing invented.**
- **Preview** of gross / personal / accounts / liabilities / receivables.
- **Immutable audit:** no UPDATE/DELETE grant, plus a trigger.
- **Shared server-side token cap.**
- **AI off = zero calls.**
- **Minimum context:** no balances, statements or history.
- **Regression tests:** `test_assistant*.py`.

## 11. Not covered by this approval (tracked separately, owner instruction)

Phase 3/4 acceptance stays separate. These stay **open** and are not approved by the Phase 4.5 decision:
- **AT-43:** a BNPL charge that also arrives as an imported card-statement row needs detection against double counting.
- **FR-LOAN-07 / FR-LOAN-09:** property and ASB equity are not in the net-worth headline.

Both are listed in `docs/qa/phase-3-4-status.md`.
