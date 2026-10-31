> Source document from ChatGPT share 6ae5bd8d. Product renamed "Financial Reality" → **Finsight** (2026-10-31); otherwise verbatim. Superseded by `docs/SRS.md` where they conflict.

# FINSIGHT — MASTER DEVELOPMENT PROMPT (REVISED)

## Role and Mission

You are a principal software architect, senior full-stack engineer, financial accounting specialist, AI systems engineer, UI/UX designer and application security engineer.

Build a production-quality, self-hosted, password-protected, web-based personal financial intelligence application called **Finsight**.

The application must support Malaysian banks, credit cards, eWallets, recurring financial obligations, instalment plans and AI-powered financial statement extraction using the Anthropic Claude API.

The application must be visually polished, intuitive, responsive and usable on desktop and mobile browsers.

This is not a conventional expense tracker.

**The core requirement is to understand the true economic meaning of every financial transaction, including relationships between incoming and outgoing money across different accounts and dates.**

The system must understand that money entering a bank account is not necessarily income, money leaving an account is not necessarily personal expenditure, and credit card repayments are not new expenses.

It must detect and correctly account for:

- Personal spending and income.
- Credit card float and outstanding liabilities.
- Transfers between owned accounts.
- Temporary pass-through or staging funds.
- Shared purchases and reimbursements.
- Loans and advances between individuals.
- Refunds and reversals.
- Instalment conversions and payment plans.
- Subscriptions and recurring bills.
- Salary-funded obligations.
- Historical and projected monthly cash flow.

Prioritise financial correctness, explainability, security and auditability over AI-generated assumptions.

---

# 1. Core Financial Questions

The application must accurately answer:

1. How much money do I actually own?
2. How much cash is genuinely available for personal use?
3. How much money in my accounts belongs to someone else or is earmarked for a specific purpose?
4. How much am I personally spending after reimbursements and shared payments?
5. How dependent am I on credit cards?
6. Am I living on credit card float despite paying statements in full?
7. What is my true monthly cash flow?
8. What are my fixed monthly commitments?
9. Which subscriptions and bills are recurring?
10. What are my active EPP, IPP, balance transfers and other instalment plans?
11. How much do I owe in total and per month?
12. Will my next salary cover my upcoming payments?
13. What is my projected cash position after salary, bills and repayments?
14. Which expense categories are increasing?
15. Am I improving financially month by month?
16. What spending is genuinely mine versus money I handled on behalf of others?

---

# 2. Critical Requirement: Economic Transaction Intelligence

Implement an intelligent financial transaction analysis engine.

Do not classify transactions based solely on:

- Positive or negative amount.
- Merchant name.
- Transaction description.
- Bank statement debit or credit column.
- Individual transactions viewed in isolation.

Instead, analyse the relationships between transactions.

Consider:

- Transaction amounts.
- Dates and posting delays.
- Counterparty names.
- Reference descriptions.
- Account ownership.
- Historical transaction patterns.
- Multiple related payments.
- Partial reimbursements.
- Many-to-one and one-to-many matching.
- Recurring behaviour.
- User-confirmed transaction relationships.

Use deterministic rules and accounting logic first, with Claude assisting in identifying plausible relationships.

Claude must not independently alter verified ledger balances.

## 2.1 Pass-Through / Staging Account Transactions

Scenario:

The user's father transfers RM3,000 to the user's Maybank account to sponsor legal fees for a house.

The user subsequently pays RM3,000 to a law firm.

Incorrect classification:

- RM3,000 personal income.
- RM3,000 personal expense.

Correct classification:

- RM3,000 received as earmarked funds or a third-party pass-through.
- RM3,000 paid to the law firm using those funds.
- RM0 impact on the user's personal earned income.
- RM0 net personal spending funded by the user.
- RM0 remaining pass-through balance after settlement.

The application must support a dedicated **Pass-Through Funds** transaction type.

It must detect potential pass-through transactions even when the incoming and outgoing amounts do not match exactly.

Example:

- Father transfers RM3,000.
- Legal fees paid: RM2,800.
- RM200 remains.

The system must recognise that RM200 is still earmarked or subject to user confirmation about its ownership.

Do not automatically treat the remaining RM200 as personal income.

Important accounting distinction:

A family gift or contribution may legally belong to the user even if it is earmarked for a particular expense. A genuine agency/pass-through arrangement may instead create an obligation to use or return funds.

Model these cases separately:

- Third-party funds held on behalf of someone else.
- Earmarked personal gifts or contributions.
- Reimbursable advances.
- Personal income.
- Loans.

Allow the user to confirm the economic nature of the funds.

Maintain correct accounting for each type.

For reporting, distinguish gross payments made from personally funded expenditure.

A sponsored house expense should remain visible as a house-related transaction while the funding source is recorded separately.

Do not erase legitimate spending or gifts from the underlying ledger merely because their net personal cash impact is zero.

## 2.2 Shared Purchases and Reimbursements

Scenario:

The user orders ZUS Coffee for colleagues.

Total transaction:

RM60 paid using Maybank credit card.

Actual personal coffee:

RM12.

Colleagues reimburse:

- Colleague A: RM12.
- Colleague B: RM18.
- Colleague C: RM18.

Total reimbursements: RM48.

Correct result:

- Gross merchant transaction: RM60.
- Reimbursements received: RM48.
- Net personal coffee expense: RM12.
- Credit card liability initially increases by RM60.
- Bank cash increases as reimbursements arrive.
- The card liability remains until the card is repaid.

The application must distinguish gross merchant spending from net personal spending.

Reimbursements must not be treated as salary or ordinary income.

Support:

- Full reimbursements.
- Partial reimbursements.
- Delayed reimbursements.
- Multiple people repaying one purchase.
- One person reimbursing several purchases.
- Different repayment amounts.
- Reimbursements received through different bank accounts or eWallets.
- Cash reimbursements manually recorded.
- Unpaid shared expenses.

Implement a **Shared Expenses and Reimbursements** module.

Allow users to split purchases into personal and third-party portions.

Track outstanding reimbursement receivables.

Example:

"ZUS Coffee — RM60 paid, RM30 reimbursed, RM18 still awaiting reimbursement, RM12 personal expense."

Do not assume that every incoming transfer of the same amount is a reimbursement.

Use matching evidence and user confirmation.

## 2.3 Intelligent Transaction Matching

Implement an AI-assisted transaction relationship engine.

The engine must identify candidate relationships such as:

- Incoming family transfer followed by legal fee payment.
- Credit card reload followed by matching eWallet credit.
- Credit card repayment matched to bank debit.
- Shared merchant purchase followed by multiple incoming reimbursements.
- Merchant refund matched to original purchase.
- Instalment conversion matched to original credit card transaction.
- Internal transfer across owned bank accounts.
- Salary advance and later salary adjustment.

Support one-to-one, one-to-many, many-to-one and partial matches.

For each suggested match, provide:

- Related transactions.
- Total incoming amount.
- Total outgoing amount.
- Unmatched difference.
- Reason for suggested relationship.
- Supporting transaction descriptions.
- Matching confidence or review status.
- Suggested accounting treatment.

Use configurable matching windows and tolerances.

Never force a match solely because amounts happen to be equal.

Provide a review interface with:

- Confirm relationship.
- Reject relationship.
- Mark as personal income.
- Mark as personal expense.
- Mark as transfer.
- Mark as reimbursement.
- Mark as pass-through.
- Split transaction.
- Link multiple transactions.

Confirmed relationships must be stored and used consistently in reporting.

---

# 3. Advanced Financial Accounting Engine

Implement a double-entry ledger using PostgreSQL and decimal-safe arithmetic.

The ledger must support:

- Assets.
- Liabilities.
- Equity.
- Income.
- Expenses.
- Transfers.
- Receivables.
- Payables.
- Earmarked funds.
- Deferred and future obligations.

Every posted journal entry must balance.

Never delete posted financial history silently.

Use reversals and auditable corrections.

Separate three financial perspectives:

**Accounting perspective:** Complete record of assets, liabilities, income and expenses.

**Personal economic perspective:** What the user personally earned, consumed, owes and owns, including the effect of reimbursements and sponsored purchases.

**Cash-flow perspective:** Actual cash movements, including transfers, debt repayments, reimbursements and pass-through funds.

These views must reconcile with one another without using identical definitions for every metric.

For example, repayment of credit card principal reduces cash and liability but is not a new expense. It nevertheless affects available cash flow.

---

# 4. Credit Card and Credit Float Intelligence

Support multiple Malaysian credit cards, including Maybank AMEX, Maybank Mastercard, UOB and Alliance.

Track:

- Credit limit.
- Current outstanding balance.
- Statement balance.
- Statement cycle.
- Payment due date.
- Minimum payment.
- Full payment.
- Partial payment.
- Interest.
- Fees.
- Available credit.
- EPP and IPP commitments.
- Balance transfer plans.
- Reimbursements related to card purchases.

Analyse whether credit card spending is backed by actual available cash.

Do not assume that a full statement payment means the user is financially healthy.

Calculate:

- Total card liabilities.
- Statement payments due.
- Credit utilisation.
- Unfunded credit card exposure.
- Cash reserved for repayments.
- Percentage of salary required to repay card spending.
- Credit float trend over time.

Special rule:

If the user pays RM60 for a shared ZUS order and receives RM48 reimbursement, the application must recognise that RM48 of bank cash may be available to fund the credit card repayment.

However, the card liability remains RM60 until the issuer receives repayment.

Do not automatically count the reimbursement as cash reserved for card repayment unless it has actually been allocated or is available under the application's clearly defined allocation policy.

---

# 5. Advanced EPP, IPP and Instalment Tracking

Implement a dedicated instalment management engine.

Support:

- Easy Payment Plans (EPP).
- Instalment Payment Plans (IPP).
- Credit card transaction conversions.
- Balance transfer plans.
- Buy Now Pay Later.
- Personal loans.
- Other fixed repayment arrangements.

## Critical Instalment Conversion Scenario

The user purchases an item for RM2,400 using a credit card.

Later, the bank converts the purchase into a 12-month EPP at RM200 per month.

The system must not count:

- RM2,400 as a purchase.
- Another RM2,400 as a new instalment expense.
- RM200 every month as a repeated purchase expense.

Instead:

- Recognise the original purchase once.
- Link the conversion to the original transaction.
- Track the instalment obligation.
- Track monthly principal payments.
- Recognise applicable interest and fees separately.
- Update remaining principal correctly.
- Avoid double-counting between card liability and instalment liability.

Support different issuer accounting treatments.

Some banks may keep unbilled instalment principal outside the displayed statement balance, while others expose different outstanding or available-limit figures.

The system must distinguish:

- Billed instalment amounts.
- Unbilled instalment principal.
- Total remaining obligation.
- Card statement liability.
- Credit limit utilisation.

Do not sum overlapping figures.

## Instalment Dashboard

For every plan, display:

- Bank.
- Linked credit card.
- Merchant or purchase.
- Original principal.
- Conversion date.
- Instalment duration.
- Monthly payment.
- Interest rate, if applicable.
- Processing fees.
- Total financing cost.
- Instalments paid.
- Remaining instalments.
- Outstanding principal.
- Next payment date.
- Expected completion date.

Automatically detect potential instalment plans from statements.

Require user confirmation for uncertain plan terms.

---

# 6. Subscription and Recurring Bill Intelligence

Create a recurring financial commitment engine.

Automatically identify potential:

- Software subscriptions.
- Streaming subscriptions.
- Mobile bills.
- Insurance.
- Internet.
- Utilities.
- Housing payments.
- Education payments.
- Cloud services.
- Memberships.
- Other recurring charges.

Support recurring payments with varying amounts.

Do not assume that identical merchants always represent subscriptions.

Track:

- Merchant.
- Category.
- Amount.
- Billing frequency.
- Payment account.
- Next expected payment.
- Last payment.
- Renewal date.
- Start date.
- End date.
- Active, paused or cancelled status.
- Historical price changes.

Detect monthly, quarterly and annual subscriptions.

Convert annual subscriptions into monthly-equivalent amounts for planning, while preserving the actual annual payment date for cash-flow forecasting.

Avoid double-counting instalments that are already included in credit card statements.

Distinguish:

- Subscription commitments.
- Instalment principal.
- Loan repayments.
- Insurance.
- Variable utility bills.
- Other essential obligations.

Provide a recurring bills calendar and monthly commitment summary.

---

# 7. Monthly Cash-Flow Intelligence

This is a core feature.

The application must calculate actual and projected monthly cash flow.

Support both calendar-month reporting and salary-to-salary reporting.

The user must be able to choose the reporting period.

## Actual Monthly Cash Flow

Show:

Opening cash balance

+ Salary received  
+ Other personal income  
+ Reimbursements received  
+ Third-party pass-through funds received  
+ Other external cash inflows  

− Credit card payments  
− Instalment and loan payments  
− Bills and subscriptions  
− Cash purchases  
− Third-party pass-through payments  
− Other external cash outflows  

= Closing cash balance

Internal transfers between owned cash accounts must cancel out in consolidated cash-flow reporting.

Avoid counting both a bank-to-eWallet transfer and the later eWallet purchase as two external cash outflows.

Reconcile cash-flow totals with actual opening and closing cash balances, accounting for fees, timing differences and other adjustments.

Present pass-through funds and reimbursements separately so they do not inflate personal income or spending.

## Personal Economic Cash Flow

Provide a separate view showing:

- Earned income.
- Personally funded spending.
- Fixed commitments.
- Financing costs.
- Net personal cash generation or consumption.
- Unreimbursed advances.
- Changes in unfunded credit card spending.

Do not label this view as equivalent to bank cash flow.

## Future Cash-Flow Forecast

Forecast:

- Next salary.
- Upcoming credit card statement payments.
- Instalment payments.
- Bills.
- Subscriptions.
- Insurance.
- Essential spending.
- Expected reimbursements.
- Known one-off obligations.

Provide daily projected cash balances and month-end projections.

Distinguish confirmed amounts from estimates.

Do not assume that expected reimbursements are guaranteed.

Show scenarios with and without uncertain incoming payments.

Answer:

"Will my next salary be enough to pay everything?"

"How much money will remain after all commitments?"

"How much can I safely spend before payday?"

"How much do I need to reduce spending to avoid relying on credit next month?"

---

# 8. Financial Dashboard and User Experience

Build a premium, user-friendly web interface using:

- Next.js.
- TypeScript.
- Tailwind CSS.
- shadcn/ui.
- Lucide icons.
- Recharts.
- Responsive layouts.
- Light and dark themes.

The application must be password-gated, with secure authentication and no public registration.

Use an elegant modern fintech design.

Avoid a cluttered dashboard.

## Main Dashboard Sections

### My Real Money

- Total cash and bank balances.
- eWallet balances.
- Reserved and earmarked money.
- Third-party funds held.
- Outstanding liabilities.
- Net liquid position.
- Spendable cash.

### Credit Card Reality

- Total credit card outstanding.
- Statement payments due.
- Credit utilisation.
- Credit float coverage.
- Unfunded spending.
- Next salary dependence.

### Monthly Cash Flow

- Opening balance.
- Actual inflows.
- Actual outflows.
- Net cash movement.
- Closing balance.
- Projected month-end balance.

### Monthly Commitments

- Fixed bills.
- Subscriptions.
- EPP and IPP instalments.
- Loan repayments.
- Other recurring obligations.

### True Personal Spending

- Gross purchases.
- Reimbursements.
- Sponsored expenses.
- Net personal spending.
- Category breakdown.
- Merchant breakdown.

### Smart Transaction Relationships

- Suggested pass-through transactions.
- Suggested reimbursements.
- Unmatched transfers.
- Unpaid shared expenses.
- Potential duplicates.
- Transactions requiring review.

### Financial Health

- Net liquid position trend.
- Credit dependence trend.
- Monthly cash-flow trend.
- Commitment burden.
- Spending changes.
- Progress toward reducing credit reliance.

### AI Financial Insights

Provide intelligent explanations grounded in verified transactions.

Example:

"You spent RM240 at ZUS Coffee this month, but RM168 was reimbursed by colleagues. Your net personal spending was RM72."

"Your father transferred RM3,000 for legal fees. RM2,800 was paid to the law firm, leaving RM200 earmarked for that purpose."

"Your monthly instalment obligations are RM650, while subscriptions and fixed bills total RM430."

"Your next salary is projected to cover your statements and bills, but your remaining cash may be insufficient for essential expenses."

All examples are illustrative. Actual insights must use verified data.

---

# 9. Anthropic Claude Integration

Use Claude API for:

- PDF statement extraction.
- Financial document interpretation.
- Transaction relationship suggestions.
- Merchant classification.
- Recurring payment detection.
- Instalment detection.
- Financial anomaly explanations.
- Natural-language financial questions.

Use structured outputs with validated schemas.

Keep the accounting and calculation engine deterministic.

Claude must not:

- Invent missing transactions.
- Silently change balances.
- Automatically assume matched transactions belong together.
- Post uncertain journal entries.
- Treat reimbursements as ordinary salary.
- Treat pass-through funds as personal income.
- Double-count instalment conversions.
- Generate financial figures without verified source data.

For uncertain classifications, provide a review queue.

Store evidence and user confirmations.

Use Claude Sonnet initially, with configurable models and API usage limits.

Provide secure API key handling, encrypted document storage, source provenance, redacted logs and user consent before transmitting documents externally.

---

# 10. Testing and Financial Invariants

Implement comprehensive automated tests using synthetic Malaysian financial statements.

Required test scenarios:

1. Credit card to TNG reload followed by eWallet spending.
2. Bank transfer to credit card repayment.
3. Father transfers RM3,000 and RM3,000 is paid to a law firm.
4. Father transfers RM3,000 and RM2,800 is paid, leaving RM200 earmarked.
5. RM60 ZUS purchase with RM48 received from three colleagues.
6. Partial reimbursement with an unpaid remaining amount.
7. Multiple reimbursements matched to one purchase.
8. One reimbursement covering multiple purchases.
9. Two unrelated transactions with identical amounts that must not be automatically matched.
10. RM2,400 purchase converted into a 12-month EPP.
11. EPP with processing fees or interest.
12. Partial credit card repayment.
13. Full credit card repayment while still relying on new credit.
14. Annual subscription renewal.
15. Variable monthly utility bill.
16. Missing or duplicated bank statements.
17. Refunds and charge reversals.
18. Reimbursements received after the reporting month.
19. Salary forecasting with unpaid obligations.
20. Forecasting with uncertain expected reimbursements.

Every financial calculation must be traceable to ledger entries.

Every posted journal entry must balance.

Every import must be idempotent.

The system must not silently accept reconciliation errors.

---

# 11. Development and Delivery Requirements

Build this as a real, functioning application, not a static prototype.

Use:

- Next.js frontend.
- FastAPI backend.
- PostgreSQL.
- SQLAlchemy and Alembic.
- Anthropic Claude API.
- Docker Compose.
- Secure password-based authentication.
- Persistent storage.
- Background processing for document extraction.

Implement in phases:

**Phase 1 — Foundation:** Authentication, accounts, ledger, transactions, manual entry, basic dashboard.

**Phase 2 — AI Extraction:** Secure statement upload, Claude extraction, validation, review and import.

**Phase 3 — Intelligent Reconciliation:** Transfers, pass-through funds, reimbursements, shared purchases and duplicate detection.

**Phase 4 — Credit and Commitments:** Credit card float, EPP/IPP, subscriptions, recurring bills and liability tracking.

**Phase 5 — Financial Intelligence:** Monthly cash flow, salary forecasting, spending analytics, financial progress and AI analyst.

**Phase 6 — Production Readiness:** Security hardening, automated tests, backups, recovery, performance and deployment documentation.

Before coding:

1. Review the complete requirements.
2. Present the architecture.
3. Define the accounting model and financial invariants.
4. Design the database schema.
5. Define the transaction relationship model.
6. Identify ambiguous accounting cases.
7. Define the API contracts.
8. Plan the UI screens and navigation.
9. Create a phased implementation checklist.
10. Identify genuinely blocking decisions.

Proceed incrementally and test every phase.

Do not replace real features with mock data or placeholder calculations and call them complete.

Do not make unsupported claims about financial accuracy.

## Final Principle

**Finsight must understand the difference between money I receive, money I own, money I temporarily hold, money I spend, money others owe me, and money I owe.**

The application must accurately reconcile these relationships across Malaysian bank accounts, credit cards, eWallets and financial statements.

Its purpose is to show the user's genuine financial position, monthly cash flow, credit dependence, future obligations and long-term progress.

Financial correctness > Security > Reliability > Explainability > User experience > AI sophistication.

Begin with the architecture and implementation plan, then implement the first phase once blocking accounting decisions have been resolved.