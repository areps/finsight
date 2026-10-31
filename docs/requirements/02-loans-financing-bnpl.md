> Source document from ChatGPT share 6ae5bd8d. Product renamed "Financial Reality" → **Finsight** (2026-10-31); otherwise verbatim. Superseded by `docs/SRS.md` where they conflict.

# FINSIGHT — ADDITIONAL REQUIREMENTS: COMPREHENSIVE LOANS, FINANCING & BNPL INTELLIGENCE

Integrate the following requirements into the existing Finsight architecture, accounting engine, statement extraction pipeline, dashboard, forecasting system and AI financial analyst.

These are mandatory functional requirements, not optional enhancements.

## 1. Comprehensive Liability Management

Finsight must support all major forms of personal debt, financing and deferred-payment obligations commonly used in Malaysia.

The application must not focus exclusively on credit cards.

Support the following liability types:

### A. Bank Financing

- Housing loans and home financing.
- Conventional mortgages.
- Islamic home financing.
- ASB Financing (ASBF).
- Personal loans and personal financing.
- Vehicle hire purchase.
- Education loans.
- Other secured and unsecured bank financing.

### B. Credit Card Financing

- Conventional credit card balances.
- Islamic credit card balances.
- Easy Payment Plans (EPP).
- Instalment Payment Plans (IPP).
- Balance transfer plans.
- Cash instalment plans.
- Card-based financing conversions.

### C. Buy Now Pay Later (BNPL)

Support dedicated integrations or manual/import-based tracking for:

- Shopee SPayLater.
- TikTok PayLater.
- Atome.
- Grab PayLater.
- Other Malaysian BNPL providers.

Do not assume official APIs are available. Support manual entries, statement imports, screenshots and exported records where authorised.

### D. Non-Bank Lending

Support:

- Shopee SLoan.
- Licensed non-bank personal loans.
- Fintech lending products.
- Employer advances.
- Family and personal loans.
- Other contractual borrowing arrangements.

Keep non-bank loans distinct from BNPL and ordinary credit card balances.

Each financing product must have its own repayment schedule, fees, interest or profit structure, and outstanding liability.

---

## 2. Unified Liabilities Dashboard

Create a dedicated **Loans & Financing** section.

The dashboard must show:

- Total outstanding liabilities.
- Total monthly debt servicing.
- Total principal outstanding.
- Total estimated future interest/profit.
- Amount due in the next 7 days.
- Amount due in the next 30 days.
- Overdue payments.
- Upcoming maturity dates.
- Secured versus unsecured debt.
- Bank versus non-bank financing.
- Short-term versus long-term liabilities.

Provide a breakdown by financing type.

For example:

| Financing | Outstanding | Monthly Payment |
|---|---:|---:|
| Housing loan | RM265,000 | RM1,300 |
| ASBF | RM35,000 | RM230 |
| Credit cards | RM5,000 | Variable |
| SPayLater | RM1,200 | RM300 |
| TikTok PayLater | RM450 | RM150 |
| Atome | RM600 | RM200 |
| SLoan | RM2,000 | RM227 |

All values are illustrative.

Do not use fictional balances as real user data.

Show both total debt outstanding and monthly payments required.

Do not add credit card purchases and their related BNPL or instalment liabilities twice.

---

## 3. Housing Loan Intelligence

Implement a dedicated mortgage management module.

Support:

- Original property purchase price.
- Original loan amount.
- Current outstanding principal.
- Interest or profit rate.
- Effective rate changes.
- Base rate or benchmark-linked financing.
- Loan tenure.
- Remaining tenure.
- Monthly instalment.
- Repayment due date.
- Disbursement dates.
- Progressive disbursements.
- Interest-only or progressive interest periods.
- Full repayment commencement date.
- Lock-in periods.
- Early settlement conditions.
- Additional principal payments.
- Redraw and flexi-loan arrangements, where applicable.

### Progressive Disbursement

For Malaysian properties under construction, the application must understand that a housing loan may be disbursed progressively.

Monthly interest or profit charges may occur before the full instalment begins.

Do not assume the entire approved loan has already been disbursed.

Distinguish:

- Approved loan facility.
- Amount disbursed.
- Undisbursed amount.
- Current outstanding balance.
- Progressive interest/profit payments.
- Full instalment obligations.

### Mortgage Accounting

When a monthly instalment is paid:

- Principal reduces the housing loan liability.
- Interest/profit is recognised as financing expense.
- Fees are recognised separately.
- Cash decreases by the total payment.

Do not classify the entire instalment as a new consumption expense.

Track property value as a separate asset, using purchase price or explicitly labelled estimates.

Calculate property equity:

Property value − outstanding secured housing debt.

Do not confuse property equity with spendable cash.

---

## 4. ASB Financing (ASBF) Intelligence

Create a dedicated ASBF module.

ASBF is not simply another personal loan.

It is financing associated with ASB investment units.

Track:

- Financing institution.
- Original financing amount.
- Current outstanding financing balance.
- Financing tenure.
- Monthly instalment.
- Interest/profit rate.
- Rate revisions.
- Remaining financing tenure.
- ASB units financed.
- Current ASB unit holdings.
- Investment value.
- Annual distributions.
- Distribution reinvestments.
- Takaful or insurance charges, where applicable.
- Settlement conditions and applicable fees.

### ASBF Financial Position

Distinguish:

1. ASB investment asset value.
2. ASBF outstanding financing liability.
3. Monthly financing cash outflow.
4. Interest/profit expense.
5. Principal repayment.
6. Investment distributions.
7. Net investment equity.

Calculate:

ASBF net equity = ASB investment value − related financing liability.

Do not automatically treat ASB distributions as available cash if they are reinvested.

Do not count the entire ASBF monthly instalment as investment expense.

Support optional long-term projections using explicitly stated assumptions, with no guaranteed returns.

---

## 5. BNPL Intelligence

Implement a unified BNPL tracking module.

Each BNPL transaction must be tracked at the purchase or financing-plan level, not merely as an aggregated monthly bill.

For each purchase, track:

- Provider.
- Merchant.
- Purchase date.
- Original purchase amount.
- Down payment.
- Amount financed.
- Number of instalments.
- Monthly or scheduled payment amount.
- Payment dates.
- Instalments paid.
- Instalments remaining.
- Outstanding principal.
- Processing fees.
- Late fees.
- Interest/profit charges, if applicable.
- Payment source.
- Settlement status.

Support instalment schedules that are not monthly, including fortnightly payments and irregular due dates.

### Example: Shopee SPayLater

Suppose the user purchases an item costing RM600 using SPayLater, payable over three months.

Correct accounting:

- Record the RM600 purchase once.
- Recognise the associated financing liability.
- Record each instalment as a liability repayment.
- Recognise financing fees separately.
- Do not count the purchase again every month.
- Include actual instalment cash outflows in monthly cash-flow forecasts.

### Example: Atome

Suppose a RM300 purchase is split into three RM100 payments.

The application must recognise:

- RM300 total purchase.
- RM300 total payment obligation.
- RM100 paid initially, if applicable.
- RM200 remaining liability after the initial payment.
- Future scheduled payments.

Do not assume every Atome plan has identical terms.

### BNPL Repayments Using Credit Cards

This is a critical reconciliation case.

Suppose:

- RM300 item purchased through BNPL.
- RM100 instalment charged to Maybank credit card.
- Maybank statement later paid using bank cash.

Correct accounting:

- RM300 original purchase is recognised once.
- RM100 BNPL liability is settled when charged to the card.
- RM100 credit card liability is created.
- The later bank payment settles the credit card liability.
- No duplicate expense is created.

The system must correctly model debt moving between providers.

---

## 6. Non-Bank Loan Intelligence

Support Shopee SLoan and other non-bank lending products.

Track:

- Original loan principal.
- Disbursement date.
- Actual cash received.
- Upfront deductions.
- Processing fees.
- Net proceeds.
- Interest/profit rate.
- Effective financing cost, where calculable.
- Repayment tenure.
- Instalment schedule.
- Outstanding principal.
- Accrued interest.
- Late fees.
- Early settlement terms.
- Total repayment obligation.

### Example: Shopee SLoan

Suppose the user receives RM2,000 in loan proceeds.

The system must not classify RM2,000 as earned income.

It must recognise the loan liability and the cash received, accounting separately for any deducted fees.

When monthly instalments are paid:

- Principal reduces the outstanding loan.
- Interest and financing charges are recognised as expenses.
- Cash decreases by the actual payment.

Support refinancing, early repayment, restructuring and settlement where applicable.

---

## 7. Universal Debt Repayment Schedule

Implement a consolidated repayment calendar combining:

- Housing loan instalments.
- ASBF instalments.
- Credit card payments.
- EPP/IPP payments.
- SPayLater payments.
- TikTok PayLater payments.
- Atome payments.
- SLoan repayments.
- Personal loan repayments.
- Other financing obligations.

Display:

- Daily upcoming payments.
- Weekly payment totals.
- Monthly payment totals.
- Next salary date.
- Expected cash remaining after payments.
- Overdue amounts.
- Potential shortfalls.

The repayment calendar must distinguish:

- Confirmed contractual payments.
- Estimated variable payments.
- Minimum required payments.
- Optional additional repayments.
- Payments already made.

Avoid double-counting a loan or instalment payment already included in a credit card statement.

---

## 8. Monthly Debt Servicing and Cash Flow

Extend the monthly cash-flow engine to include all liability types.

Calculate:

Monthly net cash income

− Housing loan cash payments  
− ASBF cash payments  
− Credit card statement payments  
− BNPL payments not already counted through card payments  
− Non-bank loan repayments  
− Other loan repayments  
− Bills and subscriptions  
− Essential living expenses  
− Other personal cash outflows  

= Projected cash remaining

This is a cash-flow calculation, not an accounting profit calculation.

Do not subtract the same payment twice.

If BNPL is repaid through a credit card, the actual bank cash outflow occurs when the card is paid, while the BNPL liability is settled earlier.

Show both:

- Cash payment timing.
- Underlying liability settlement timing.

Calculate:

- Monthly debt service obligations.
- Debt service as a percentage of net income.
- Fixed commitment ratio.
- Projected post-commitment cash.
- Unfunded short-term obligations.
- Total scheduled payments before the next payday.

Clearly distinguish household commitments from optional spending.

---

## 9. Advanced Debt and Financial Health Analytics

Create indicators for:

### Debt Service Ratio

Monthly required debt repayments divided by monthly income.

Support gross-income and net-income variants with clear labels.

Do not label this an official bank DSR assessment.

### Short-Term Debt Pressure

Required payments due within the next 30 days compared with available cash and confirmed incoming income.

### Credit and BNPL Dependency

Measure how much current consumption is funded through:

- Credit cards.
- BNPL.
- Personal loans.
- Other short-term borrowing.

Avoid treating mortgage borrowing and ASBF financing as ordinary daily-consumption credit.

### Net Worth

Calculate:

Total recorded assets − total recorded liabilities.

Include property and ASB investment assets when their values are available.

Label stale or estimated asset valuations.

### Liquid Financial Position

Calculate liquid assets less short-term liabilities.

Exclude property equity and other illiquid assets from immediately spendable cash.

### Debt Reduction Progress

Track:

- Outstanding debt by category.
- Principal reduction over time.
- New borrowing.
- Interest and financing charges.
- Debt servicing burden.
- Changes in short-term credit dependence.

A reduction in credit card balances accompanied by increased SLoan or BNPL debt must not automatically be presented as financial improvement.

---

## 10. AI Debt Intelligence

Extend the Claude-powered financial analyst to understand the entire liability portfolio.

It must answer questions such as:

- How much do I owe across every provider?
- How much do I need to pay next month?
- What percentage of my salary goes toward debt?
- Which loan has the highest financing cost?
- How much housing loan principal have I repaid?
- What is my current ASBF net investment position?
- How many BNPL plans are active?
- Which SPayLater purchases are still unpaid?
- How much SLoan principal remains?
- What happens if I take another RM1,000 BNPL purchase?
- Can I afford my upcoming housing instalment?
- Am I replacing credit card debt with BNPL or other loans?
- How much will I save if I settle a financing plan early?

The AI must retrieve verified data from the accounting and repayment engines.

Never fabricate loan terms, balances, rates, instalment schedules or settlement penalties.

If information is unavailable, explain what data is missing.

---

## 11. Data Extraction for Financing Documents

Extend Claude document processing to support:

- Housing loan statements.
- Mortgage repayment schedules.
- ASBF statements.
- Personal loan statements.
- Loan agreements.
- BNPL transaction records.
- EPP/IPP conversion notices.
- Financing settlement quotations.
- Repayment screenshots.
- CSV and Excel exports.

Extract applicable fields such as:

- Financing amount.
- Outstanding principal.
- Instalment amount.
- Repayment schedule.
- Interest/profit rate.
- Effective rate.
- Fees.
- Maturity date.
- Remaining tenure.
- Total repayment.
- Settlement amount.

Do not assume a statement's total outstanding amount is always principal.

Distinguish principal, accrued charges, unbilled obligations and future financing costs.

Require confirmation when financing terms are unclear.

---

## 12. UI/UX Additions

Add the following navigation sections:

- **Loans & Financing**
- **BNPL Tracker**
- **Instalment Plans**
- **Debt Repayment Calendar**
- **Debt Analytics**

Provide a unified liabilities overview with the ability to drill down into individual providers and financing plans.

Use clear visual distinctions between:

- Long-term secured financing.
- Investment-linked financing.
- Unsecured personal loans.
- Credit cards.
- BNPL.
- Instalment conversions.

The dashboard should highlight monthly repayment obligations without making the interface unnecessarily alarming.

Provide expandable breakdowns, payment schedules, historical charts and progress indicators.

Every financial number should be explainable through its underlying transactions.

---

## 13. Additional Automated Test Scenarios

Implement tests for:

1. Progressive housing loan disbursement.
2. Mortgage principal and interest allocation.
3. Housing loan rate changes.
4. ASBF principal repayment and investment asset tracking.
5. ASB distributions reinvested rather than withdrawn.
6. SPayLater purchase split across instalments.
7. TikTok PayLater payment schedule.
8. Atome initial payment and remaining liability.
9. BNPL instalment charged to a credit card.
10. SLoan disbursement with upfront deductions.
11. SLoan principal and interest allocation.
12. EPP conversion of an existing credit card purchase.
13. Duplicate liabilities across credit card and BNPL statements.
14. Early settlement with applicable fees or rebates.
15. Missed payment and late fee recognition.
16. Multiple repayment dates within one month.
17. Debt reduction offset by new borrowing.
18. Forecasting when salary cannot cover all required repayments.
19. Loan statement balances that include unearned future financing charges.
20. Missing loan statements and estimated balances.

All tests must verify accounting consistency and prevent double-counting.

---

## 14. Development Integration Instructions

Integrate these features into the existing architecture rather than creating disconnected tracking modules.

Use a unified liability model with provider-specific extensions.

Separate:

- Loan contracts.
- Financing plans.
- Payment schedules.
- Actual payment transactions.
- Outstanding balances.
- Interest/profit accruals.
- Linked assets.
- Related credit card transactions.

Use proper database relationships and referential integrity.

Support both manual entry and AI-assisted document extraction.

All debt modules must feed into:

- Main dashboard.
- Monthly cash-flow forecast.
- Financial health analysis.
- AI financial analyst.
- Historical reporting.
- Upcoming payment calendar.

Implement these features incrementally with automated accounting tests.

**Final objective: Finsight must understand every financial obligation, not just credit card debt, and provide a consolidated, accurate view of how borrowing affects the user's actual cash flow, net worth, financial resilience and future spending capacity.**