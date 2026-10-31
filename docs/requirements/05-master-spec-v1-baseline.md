> Source document from ChatGPT share 6ae5bd8d. Product renamed "Financial Reality" → **Finsight** (2026-10-31); otherwise verbatim. Superseded by `docs/SRS.md` where they conflict.

# MASTER DEVELOPMENT PROMPT — FINSIGHT

## Role and Mission

You are a principal software architect, senior full-stack engineer, financial systems engineer, accounting domain specialist, UI/UX designer and application security engineer.

Your task is to design, implement, test and document a production-quality, self-hosted, web-based personal financial intelligence application named **Finsight**.

This is a personal finance application built primarily for a Malaysian user who manages multiple bank accounts, credit cards, eWallets, instalment plans and recurring financial commitments.

The application must use **Anthropic Claude API as its primary AI-powered bank statement extraction and financial document interpretation engine**.

The objective is NOT to create another generic expense tracker.

The objective is to build a financial intelligence platform that can accurately answer:

1. How much money do I actually own?
2. How much money is truly available for me to spend?
3. How dependent am I on credit cards?
4. Am I living on credit card float?
5. Where is my money actually going?
6. How much do I spend on different categories?
7. What are my monthly commitments, subscriptions and instalments?
8. How much do I owe across all credit cards?
9. Will my next salary cover my credit card statements and other commitments?
10. How much money will remain after my next salary and bills?
11. Am I becoming financially healthier or worse over time?
12. How can I gradually escape the credit card float cycle?

The application must deliver financially accurate calculations, meaningful insights, a premium user experience and reliable transaction reconciliation.

Do not treat this as a demo or mock dashboard.

Build an actual functioning application with persistent data, authentication, financial calculations, document processing, transaction management, reporting and AI-powered analysis.

---

# 1. Fundamental Problem to Solve

The user frequently experiences the following financial cycle:

- Salary is received.
- A substantial portion, sometimes nearly all, is used to pay previous credit card statements.
- Very little cash remains.
- Credit cards are used again for daily expenses.
- The next salary is used to repay those purchases.
- The cycle continues.

Importantly, the user may pay statements in full while still being financially dependent on credit.

Therefore, the application must distinguish between:

- Credit card float.
- Interest-bearing revolving credit.
- Interest-free instalment commitments.
- Actual expenses.
- Transfers between owned accounts.
- Debt repayments.
- Available cash.
- Restricted or reserved cash.
- Outstanding liabilities.
- Future obligations.

Paying a credit card statement in full does not necessarily mean the user has a healthy cash-flow position.

The system must detect this distinction.

## Critical Example: Touch 'n Go Reload

Suppose the following transactions occur:

1. Maybank credit card is charged RM200 for a Touch 'n Go eWallet reload.
2. Touch 'n Go eWallet receives RM200.
3. RM8 is subsequently spent on parking.
4. The user later repays RM200 to Maybank.

Correct accounting:

- RM200 credit card reload is a transfer from borrowed funds into an owned eWallet.
- RM200 received in TNG is the matching transfer, not income.
- RM8 parking is the actual expense.
- RM200 credit card repayment is a liability settlement, not an expense.
- The remaining RM192 is still an eWallet asset, assuming no fees or other transactions.
- The credit card liability increases upon reload and decreases upon repayment.
- No transaction should be counted twice.

If a reload fee is charged, it must be recognised separately as an expense.

The application must correctly handle this automatically or ask for user confirmation when uncertain.

This principle must apply to all supported accounts.

---

# 2. Technology Stack

Use the following preferred architecture:

Frontend:
- Next.js with TypeScript.
- Tailwind CSS.
- shadcn/ui components.
- Lucide icons.
- Recharts or an equivalent reliable charting library.
- Responsive design with mobile-first considerations.
- Progressive Web App support where practical.

Backend:
- Python with FastAPI.
- SQLAlchemy and Alembic.
- PostgreSQL.
- Pydantic for strict data validation.
- Background job processing for statement imports and AI analysis.

AI:
- Anthropic Claude API.
- Configurable model identifiers.
- Claude Sonnet as the preferred initial extraction model.
- Structured JSON outputs with strict validation.
- Configurable API key through environment variables or secure settings.
- Never expose API keys to the frontend.
- Keep model and pricing configuration changeable.

PDF and document processing:
- PyMuPDF.
- pdfplumber.
- Claude native PDF document processing.
- OCR fallback for scanned or image-only statements.
- CSV and XLSX import support.
- Local decryption of password-protected PDFs when authorised by the user.

Deployment:
- Docker Compose.
- Separate frontend, backend, database and worker services where appropriate.
- Persistent volumes.
- Environment-based configuration.
- Health checks.
- Database migrations.
- Secure backup and restore procedures.

Use decimal-safe financial arithmetic. Never use binary floating-point arithmetic for monetary calculations.

---

# 3. Authentication and Security

This is a password-gated personal application.

Implement:

- Secure login screen.
- Single-user mode initially.
- Password hashing using Argon2id.
- Secure HTTP-only session cookies.
- CSRF protection where applicable.
- Session expiration.
- Logout and session invalidation.
- Login rate limiting.
- Protection against brute-force attacks.
- Optional TOTP-based two-factor authentication.
- Account recovery through a securely generated offline recovery mechanism.
- Audit logging for security-sensitive actions.

The application must not expose financial data before authentication.

Do not allow public user registration by default.

Provide a secure initial account setup process without hardcoded credentials.

Implement appropriate protections against SQL injection, XSS, SSRF, insecure file uploads and unauthorised file access.

Use encryption for sensitive stored documents and backups, with appropriate key management.

Do not store banking passwords.

Do not attempt to bypass Malaysian banking authentication or scrape online banking sessions.

---

# 4. Malaysian Financial Institution Support

Prioritise these institutions:

- Maybank bank accounts.
- Maybank credit cards, including AMEX and Mastercard.
- UOB credit cards.
- Alliance Bank credit cards.
- CIMB accounts and credit cards.
- RHB accounts and credit cards.
- Touch 'n Go eWallet.

Design a modular bank adapter architecture so additional Malaysian banks and eWallets can be added without rewriting the core application.

Support:

- Savings account statements.
- Current account statements.
- Credit card statements.
- eWallet transaction histories.
- Instalment schedules.
- CSV and Excel transaction exports.

Do not assume that every bank uses the same statement layout.

Do not claim support for a bank until the relevant extraction adapter has been tested.

The user must also be able to create manual accounts and transactions.

---

# 5. AI-Powered Statement Extraction

Build a complete statement processing pipeline.

Workflow:

1. User uploads a PDF, CSV or XLSX statement.
2. Backend validates the file.
3. File is securely stored.
4. System identifies document type and financial institution.
5. Claude extracts structured financial information from supported PDFs.
6. Backend validates the extracted schema.
7. Reconciliation engine checks statement arithmetic.
8. System detects potential duplicates and transfers.
9. User reviews uncertain or inconsistent entries.
10. Verified transactions are committed to the accounting ledger.

Extract, when available:

- Bank name.
- Account type.
- Masked account identifier.
- Statement period.
- Statement issue date.
- Payment due date.
- Previous statement balance.
- Opening balance.
- Closing balance.
- Minimum payment.
- Statement balance.
- Current outstanding balance, if explicitly available.
- Credit limit.
- Available credit.
- Purchases.
- Cash advances.
- Interest and finance charges.
- Fees.
- Payments received.
- Refunds.
- Reversals.
- Instalment transactions.
- Transaction dates.
- Posting dates.
- Merchant descriptions.
- Debit and credit amounts.
- Currency.

Never fabricate missing fields.

Use null values and review flags when information is missing or ambiguous.

Every extracted transaction must retain source provenance, including the original document, page number and source text where available.

Store the original transaction description without destructive modification.

Claude must not be considered the final accounting authority.

The application must independently verify calculations.

## Extraction Accuracy

Implement checks for:

- Missing transactions.
- Duplicated transactions.
- Incorrect amount signs.
- Incorrect debit/credit interpretation.
- Broken table rows.
- Statement balance mismatches.
- Missing pages.
- Unsupported layouts.
- Ambiguous transactions.
- Repeated statement imports.
- Currency inconsistencies.

If validation fails, do not silently accept the imported statement.

Provide a user-friendly review interface showing the original statement alongside extracted information.

Allow users to correct extracted fields before posting them.

Maintain a record of corrections for improving future extraction rules.

Do not silently retrain or fine-tune models using sensitive documents.

---

# 6. Double-Entry Financial Ledger

Implement a proper double-entry accounting system.

The ledger must support:

Assets:
- Bank balances.
- Cash.
- eWallet balances.
- Savings.
- Other liquid assets.

Liabilities:
- Credit card outstanding balances.
- Instalment liabilities.
- Personal loans.
- Other debts.

Income:
- Salary.
- Bonuses.
- Interest income.
- Other income.

Expenses:
- Food.
- Groceries.
- Petrol.
- Toll.
- Parking.
- Shopping.
- Utilities.
- Insurance.
- Subscriptions.
- Education.
- Healthcare.
- Entertainment.
- Financing charges.
- Other categories.

Transfers:
- Bank to bank.
- Bank to eWallet.
- Credit card to eWallet.
- Bank to credit card.
- Internal account transfers.

Every posted journal entry must balance.

Implement immutable posted ledger entries with explicit reversals and corrections rather than destructive editing.

Use idempotent import operations.

Support historical balances and statement reconciliation.

Do not infer that all eWallet balances can be transferred back to a bank account.

Distinguish net worth from immediately spendable cash.

---

# 7. Intelligent Transaction Classification

Create an intelligent transaction classification engine.

Use a combination of:

- Deterministic rules.
- Merchant recognition.
- Historical user corrections.
- AI-assisted interpretation.
- Cross-account transaction matching.

Recognise:

- Expenses.
- Income.
- Transfers.
- Credit card repayments.
- Refunds.
- Reversals.
- Fees.
- Interest.
- Instalment payments.
- Internal account movements.

Transaction classification should be explainable.

For example:

"Classified as internal transfer because a matching RM200 TNG reload appeared within the configured date tolerance."

Allow users to override categories.

Remember user-confirmed merchant categorisations within the application.

Do not automatically classify every credit card charge as an expense.

---

# 8. Credit Card Intelligence Engine

This is one of the application's most important modules.

For every credit card, track:

- Issuing bank.
- Card nickname.
- Masked card number.
- Credit limit.
- Statement date.
- Statement balance.
- Payment due date.
- Minimum payment.
- Current outstanding balance.
- Pending transactions, if known.
- Payments made.
- Available credit.
- Instalment obligations.
- Interest and fees.

Distinguish statement balance from total outstanding balance.

Track credit utilisation per card and across cards.

Support cards with different statement cycles.

Support full payments, partial payments, revolving balances and instalment arrangements.

## Credit Card Float Detection

Create a Credit Float Analysis module.

Calculate:

- Outstanding credit card spending.
- Cash already reserved for repayment.
- Unfunded credit card spending.
- Percentage of card spending backed by cash.
- Estimated amount of next salary required for repayments.
- Historical changes in unfunded credit card exposure.

Avoid double-counting card-funded eWallet reloads.

Provide clear explanations of why the user is classified as dependent on credit.

Example:

"You paid your previous statement in full, but RM3,200 of your current card balance is not backed by reserved cash. Your next salary is therefore expected to fund past spending."

This must be calculated from actual financial records, not guessed by AI.

---

# 9. Instalments and Recurring Commitments

Automatically detect potential recurring financial obligations.

Examples:

- Credit card Easy Payment Plans.
- Balance transfer plans.
- Buy Now Pay Later.
- Personal loans.
- Insurance.
- Mobile bills.
- Streaming subscriptions.
- Software subscriptions.
- Education fees.
- Housing commitments.
- Other recurring payments.

Track:

- Commitment name.
- Amount.
- Billing frequency.
- Next due date.
- Payment account.
- Start date.
- End date, if applicable.
- Remaining instalments.
- Remaining principal.
- Interest or financing charges.
- Payment status.
- Auto-renewal status.

Do not assume that every repeated merchant transaction is a subscription.

Do not treat an instalment principal payment as a new expense when the original purchase has already been recognised.

Provide a monthly commitments calendar.

Allow manual confirmation and correction of detected commitments.

---

# 10. Salary and Cash-Flow Forecasting

Create a forecasting engine that answers:

"Will my next salary be enough?"

Inputs:

- Current available bank cash.
- Current eWallet balances.
- Expected salary.
- Salary payment date.
- Credit card statements due.
- Upcoming instalments.
- Recurring bills.
- Essential living expenses.
- Planned one-off expenses.
- Other expected income.

Calculate:

- Cash before salary.
- Expected cash after salary.
- Required credit card payments.
- Required commitments.
- Estimated essential spending.
- Expected remaining cash.
- Potential cash shortfalls.
- Amount of new credit required under different scenarios.

Support daily projected balances.

Do not assume future salary or expenses are guaranteed.

Distinguish confirmed obligations from estimates.

Display uncertainty where appropriate.

Support scenarios such as:

- Stop using credit cards today.
- Reduce discretionary spending by 20%.
- Pay all card statements in full.
- Make only minimum required payments.
- Allocate additional money to outstanding debt.
- Cancel selected subscriptions.
- Delay a nonessential purchase.

Show the impact on future cash flow and potential financing costs.

Do not recommend minimum-only payments without clearly displaying their likely interest and debt consequences.

---

# 11. Financial Health and Progress Monitoring

Create historical financial indicators.

Required indicators:

1. Liquid net position.
2. Spendable cash after reserved commitments.
3. Credit float coverage ratio.
4. Unfunded credit card exposure.
5. Salary commitment ratio.
6. Credit utilisation ratio.
7. Monthly income versus actual expenses.
8. Monthly cash-flow surplus or deficit.
9. Emergency cash runway.
10. Total outstanding liabilities.
11. Monthly recurring commitments.
12. Month-over-month improvement.

Track these metrics historically.

Distinguish actual changes from incomplete or missing statement data.

Never show a misleading improvement merely because a bank statement has not yet been imported.

Provide financial health explanations in plain English.

Avoid arbitrary scores without transparent calculation methods.

---

# 12. Dashboard and User Experience

The application must have a polished, modern, premium-quality interface.

Design direction:

- Clean fintech-style dashboard.
- Minimalist and elegant.
- Strong typography.
- Generous whitespace.
- Responsive layout.
- Light and dark themes.
- Subtle transitions.
- Clear data hierarchy.
- Readable charts.
- Consistent visual language.
- Accessible colour contrast.
- Excellent mobile usability.

Avoid overwhelming the user with accounting terminology.

The interface should feel approachable even though the financial engine is sophisticated.

## Main Dashboard

Include:

### Financial Overview

- Total liquid assets.
- Total liabilities.
- Net liquid position.
- Truly spendable cash.
- Outstanding credit card balances.
- Next salary date.
- Expected salary amount.
- Next statement payments.
- Monthly commitments.

### Credit Dependence

- Credit float coverage.
- Unfunded card spending.
- Credit utilisation.
- Next salary dependency.
- Credit dependence trend.

### Spending Analysis

- Spending by category.
- Spending by merchant.
- Monthly spending trend.
- Essential versus discretionary spending.
- Top spending categories.
- Unusual spending changes.

### Upcoming Obligations

- Credit card due dates.
- Instalment payments.
- Recurring bills.
- Subscription renewals.
- Upcoming large expenses.

### Financial Progress

- Historical net liquid position.
- Cash buffer trend.
- Credit card exposure trend.
- Spending versus income.
- Monthly progress summaries.

### AI Financial Insights

Show useful, evidence-based insights such as:

"Your transport spending increased by RM120 compared with last month."

"Your next salary is projected to leave RM450 after scheduled commitments."

"Your unfunded credit card spending decreased by RM300 compared with the previous statement cycle."

Every insight must be traceable to actual calculations or transactions.

## Navigation

Suggested navigation:

- Dashboard
- Transactions
- Accounts
- Credit Cards
- Instalments & Bills
- Cash-Flow Forecast
- Spending Analytics
- Financial Health
- AI Financial Analyst
- Statements & Imports
- Settings

## Statement Import Experience

Provide a polished import workflow:

1. Drag and drop files.
2. Show upload progress.
3. Display extraction progress.
4. Show identified institution and account.
5. Display extracted transactions.
6. Highlight uncertain entries.
7. Display reconciliation results.
8. Allow corrections.
9. Confirm import.
10. Show import summary.

Support importing multiple statements in a batch.

---

# 13. AI Financial Analyst

Create a conversational AI assistant inside the application.

The assistant must answer questions using verified application data.

Example questions:

- How much money do I really have?
- Why did my credit card outstanding balance increase?
- How much did I spend on petrol this month?
- What is my biggest expense category?
- Can I afford to spend RM500 today?
- Will my next salary cover my commitments?
- Which subscriptions am I paying for?
- How much do I still owe on instalments?
- Am I financially healthier than three months ago?
- How much cash should I reserve for upcoming bills?
- What happens if I stop using credit cards for 30 days?

The assistant must use structured financial data and backend calculation functions.

Do not ask Claude to perform financial arithmetic from raw transaction text.

Provide the assistant with verified figures generated by the backend.

Require explanations to reference the relevant financial records.

Clearly distinguish facts, projections, assumptions and suggestions.

The assistant must never invent account balances, payment dates, transactions or commitments.

The assistant must be read-only initially.

It must not modify ledger entries, delete records or initiate payments.

---

# 14. Data Completeness and Reliability

Implement a financial data completeness system.

The application must know:

- Which accounts have recent statements.
- Which statement periods are missing.
- Whether the latest account balances are confirmed.
- Whether transactions are awaiting review.
- Whether reconciliation has succeeded.
- Whether forecasts rely on stale information.

Example:

"Your Maybank statement is current through 25 October, but your UOB statement has not been updated since September."

Display data freshness indicators.

Do not represent incomplete financial information as a fully verified financial position.

---

# 15. Privacy and AI Cost Controls

Implement:

- Secure Anthropic API key management.
- Configurable Claude model.
- API usage tracking.
- Token usage monitoring.
- Estimated extraction cost per statement.
- Monthly AI spending limits.
- Retry limits.
- Extraction result caching.
- Duplicate document detection.
- Optional sensitive data redaction before API transmission.
- Configurable document retention.
- Manual deletion of uploaded source documents.

Never log full account numbers, banking passwords, API keys or sensitive statement contents.

Clearly inform the user when financial documents are transmitted to an external AI provider.

Do not send documents automatically without the user's consent.

Support future replacement of Claude with another extraction provider without redesigning the accounting system.

---

# 16. Testing and Quality Assurance

Implement automated tests covering:

- Double-entry ledger balancing.
- Statement arithmetic reconciliation.
- Duplicate imports.
- Transfer matching.
- Credit card repayments.
- Credit card to eWallet reloads.
- Refunds and reversals.
- Instalment accounting.
- Multiple credit cards.
- Different statement cycles.
- Partial payments.
- Full statement payments.
- Interest and fees.
- Salary forecasts.
- Cash-flow shortfalls.
- Missing statements.
- AI extraction failures.
- Invalid structured outputs.
- Concurrent import operations.
- Authentication and session security.
- Access control.
- File upload security.

Use synthetic Malaysian-style statements for automated tests.

Never include actual sensitive bank records in source control.

Create an evaluation harness that measures extraction accuracy using manually verified ground-truth statements.

The application must not be considered financially reliable merely because its interface looks correct.

---

# 17. Implementation Strategy

Do not attempt to implement the entire application in one uncontrolled coding pass.

First:

1. Inspect the existing repository, if any.
2. Propose the architecture.
3. Design the database schema.
4. Define financial accounting invariants.
5. Identify security boundaries.
6. Define the API contracts.
7. Create a phased implementation plan.
8. Identify ambiguous accounting scenarios requiring explicit decisions.

Then implement incrementally.

Recommended phases:

Phase 1:
- Project setup.
- Authentication.
- Database schema.
- Account management.
- Double-entry ledger.
- Manual transactions.
- Basic dashboard.

Phase 2:
- Secure statement upload.
- Claude API integration.
- Structured extraction.
- Statement validation.
- Import review.
- Reconciliation.

Phase 3:
- Transaction classification.
- Cross-account transfer matching.
- Credit card tracking.
- Instalment and recurring bill detection.

Phase 4:
- Credit float intelligence.
- Salary forecasting.
- Financial health indicators.
- Spending analytics.

Phase 5:
- AI financial analyst.
- Historical comparisons.
- Scenario simulation.
- Advanced dashboard.

Phase 6:
- Security hardening.
- Performance testing.
- Data accuracy testing.
- Backup and recovery.
- Production deployment.

At the end of each phase:

- Run automated tests.
- Verify financial invariants.
- Document completed features.
- Identify unresolved issues.
- Provide deployment or testing instructions.
- Do not claim completion without verification.

---

# 18. Definition of Done

The application is successful when the user can:

1. Log in securely through a web browser.
2. Add Malaysian bank accounts and credit cards.
3. Upload real bank statements.
4. Use Claude to extract statement information.
5. Review and correct extracted transactions.
6. Reconcile transfers without double-counting.
7. See accurate bank, eWallet and credit card balances.
8. Understand how much money is genuinely available.
9. Understand dependence on credit card float.
10. Track instalments and recurring commitments.
11. Forecast whether the next salary covers upcoming obligations.
12. See spending patterns and historical progress.
13. Ask the AI financial analyst questions grounded in verified records.
14. Access the application comfortably from desktop and mobile.
15. Export and back up all financial data.
16. Understand which financial figures are verified and which are estimates.

The final product must prioritise:

**Financial correctness > Data security > Reliability > User experience > AI sophistication.**

A beautiful dashboard with incorrect accounting is unacceptable.

A sophisticated AI assistant that invents financial numbers is unacceptable.

A statement importer that silently duplicates transactions is unacceptable.

The purpose of Finsight is to provide an accurate, understandable and actionable picture of the user's financial situation.

Begin by presenting the proposed architecture, database model, accounting rules, user interface structure and phased implementation plan. Then proceed with the first implementation phase after resolving any genuinely blocking design decisions.