> Source document from ChatGPT share 6ae5bd8d. Product renamed "Financial Reality" → **Finsight** (2026-10-31); otherwise verbatim. Superseded by `docs/SRS.md` where they conflict.

# FINSIGHT — ADDITIONAL REQUIREMENTS: SPENDING INTELLIGENCE, FINANCIAL WELLNESS & PERSONAL IMPROVEMENT

## Core Product Philosophy

Finsight must be a comprehensive personal financial intelligence and financial wellness platform.

Do not design it primarily as a debt tracker.

Debt management, credit card monitoring, loans, BNPL, instalments and liabilities are important, but they are only components of the user's overall financial situation.

The application must place equal importance on:

1. Spending analysis and lifestyle habits.
2. Personal cash flow and affordability.
3. Income and financial commitments.
4. Savings and financial resilience.
5. Debt and credit dependence.
6. Financial behaviour and trends.
7. Practical, achievable financial improvements.
8. Long-term financial progress.

The ultimate goal is to help the user understand their finances, make better spending decisions, reduce unnecessary financial pressure and gradually build a healthier financial position.

The application must answer not only "What happened to my money?" but also:

**"Why did it happen, what does it mean, what should I change, and am I actually improving?"**

---

# 1. Intelligent Spending Analysis

Build an advanced spending analytics engine using verified ledger transactions and AI-assisted interpretation.

The system must automatically categorise personal spending into meaningful categories.

Initial categories should include:

- Food and dining.
- Coffee and beverages.
- Groceries.
- Food delivery.
- Shopping.
- Clothing and fashion.
- Electronics and gadgets.
- Transport.
- Petrol.
- Toll.
- Parking.
- Public transportation.
- Entertainment.
- Gaming.
- Travel and accommodation.
- Personal care.
- Healthcare.
- Education.
- Insurance.
- Housing and utilities.
- Subscriptions.
- Gifts.
- Family support.
- Financing costs.
- Miscellaneous.

Support custom categories, subcategories, merchant rules and category corrections.

For example, food spending should be further analysed into:

- Restaurants.
- Fast food.
- Coffee shops.
- Food delivery.
- Convenience stores.
- Groceries.
- Workplace meals.

Shopping should distinguish:

- Essential purchases.
- Discretionary purchases.
- Clothing.
- Electronics.
- Household items.
- Gifts.
- Other purchases.

Allow users to mark purchases as essential, discretionary, exceptional or reimbursable.

Do not automatically assume that an expensive purchase is unnecessary.

## True Personal Spending

Spending analytics must account for:

- Reimbursements from colleagues.
- Shared purchases.
- Sponsored expenses.
- Pass-through funds.
- Refunds.
- Reversals.
- Credit card repayments.
- BNPL instalments.
- Loan principal repayments.
- Transfers between owned accounts.

Provide both gross transaction spending and net personally funded spending.

Example:

Gross ZUS Coffee purchases: RM240.

Colleague reimbursements: RM168.

Net personal coffee spending: RM72.

The system must not incorrectly report RM240 as the user's personal coffee consumption.

Retain the full accounting trail.

---

# 2. Spending Behaviour Intelligence

The application must go beyond categorisation.

Analyse spending behaviour over time.

Detect:

- Categories with unusually high spending.
- Increasing spending trends.
- Frequent small purchases.
- Repeated purchases from the same merchant.
- Weekend versus weekday spending.
- Salary-week spending spikes.
- End-of-month spending patterns.
- Subscription accumulation.
- Shopping frequency.
- Recurring discretionary expenses.
- Large one-off purchases.
- Changes in spending after salary increases.
- Spending patterns associated with credit card usage.

Support daily, weekly, monthly, quarterly and yearly comparisons.

Compare equivalent reporting periods rather than misleading partial months.

For example:

"Your coffee spending increased by 28% compared with your previous three-month average."

"You made 18 food delivery purchases this month."

"Your shopping spending increased after payday."

"Your transport costs are relatively stable, while dining expenses have increased."

Do not present correlation as causation.

Do not infer emotional states, compulsive behaviour or personal motivations from transactions alone.

---

# 3. AI Spending Insights

Use Claude to explain spending patterns identified by the deterministic analytics engine.

Examples of useful insights:

### Food and Dining

"You spent RM620 on dining this month, compared with RM450 last month. Most of the increase came from weekday lunches."

### Shopping

"Your shopping expenses increased by RM300, primarily due to two large purchases."

### Subscriptions

"You have eight active subscriptions costing RM285 monthly. Three have not been reviewed recently."

### Small Frequent Purchases

"You made 22 purchases below RM20, totalling RM286."

### Credit Card Spending

"Your credit card purchases increased by RM400 this month, but your actual personal spending increased by only RM150 after accounting for reimbursements."

All figures must be calculated from verified records.

Claude must not fabricate insights or invent behavioural explanations.

Each insight should link to the supporting transactions.

---

# 4. Practical Financial Improvement Recommendations

Create a dedicated **Improve My Finances** module.

This is one of the application's primary features.

The system must generate practical recommendations based on actual financial behaviour.

Recommendations must be:

- Personalised to verified spending patterns.
- Financially realistic.
- Specific and actionable.
- Quantified where possible.
- Sensitive to essential commitments.
- Non-judgmental.
- Prioritised by potential benefit.
- Compatible with the user's financial goals.

Avoid generic advice such as:

"Spend less money."

Instead, generate recommendations such as:

"Reducing food delivery from 12 orders to 8 orders per month could save approximately RM80, based on your recent average order value."

"Your subscription costs are RM240 monthly. Reviewing two infrequently used services could potentially reduce commitments by RM55."

"Reducing discretionary shopping by RM150 monthly could free RM1,800 annually, assuming the change is sustained."

Do not assume that a subscription is unused merely because the application cannot observe usage.

Ask the user to confirm whether services are still useful.

Do not recommend reducing essential spending without considering the user's circumstances.

---

# 5. Financial Improvement Simulator

Build an interactive simulation tool.

The user should be able to explore scenarios such as:

- Reduce food spending by 10%.
- Reduce shopping by RM200 per month.
- Limit coffee purchases to RM100 per month.
- Cancel a subscription.
- Reduce food delivery frequency.
- Avoid new BNPL purchases.
- Stop using credit cards for discretionary purchases.
- Increase monthly savings.
- Allocate savings toward high-cost debt.
- Build a cash buffer.

Show the estimated impact on:

- Monthly cash flow.
- Annual savings.
- Available cash.
- Credit card dependence.
- Debt repayment timelines.
- Emergency fund progress.
- Future financial resilience.

Clearly distinguish projections from guaranteed outcomes.

Use deterministic calculations with documented assumptions.

---

# 6. Personal Budget Intelligence

Implement flexible budgeting.

Support:

- Monthly category budgets.
- Weekly spending limits.
- Salary-cycle budgets.
- Essential versus discretionary budgets.
- Merchant-specific budgets.
- Savings targets.
- Sinking funds.
- One-off planned purchases.

Allow the application to recommend initial budgets based on historical spending, but require user confirmation.

Do not impose arbitrary budgeting ratios.

Support different financial circumstances, including months with unusually high unavoidable expenses.

Provide:

- Budget allocated.
- Amount spent.
- Remaining budget.
- Projected month-end spending.
- Overspending alerts.
- Historical budget performance.

For credit card and BNPL purchases, recognise budget consumption when the underlying purchase occurs, not again when the financing is repaid.

---

# 7. Savings and Financial Resilience

Create a dedicated savings and financial resilience module.

Track:

- Cash savings.
- Emergency funds.
- Sinking funds.
- Savings goals.
- Monthly savings contributions.
- Withdrawals.
- Goal progress.
- Savings consistency.
- Available cash buffers.

Distinguish savings transfers from expenses.

Example:

Moving RM300 from Maybank savings to another owned savings account is not spending.

The system should track the money as allocated savings.

Support savings goals such as:

- Emergency fund.
- Annual insurance payments.
- Car maintenance.
- Home maintenance.
- Travel.
- Education.
- Major planned purchases.

Show the impact of upcoming obligations on available savings.

Do not classify illiquid property equity or financed ASB holdings as immediately available emergency cash.

---

# 8. Financial Wellness Dashboard

Create a balanced financial wellness dashboard.

Do not let debt metrics dominate the main screen.

Organise the dashboard into six areas:

## A. Money Overview

- Total liquid assets.
- Spendable cash.
- Reserved cash.
- Net liquid position.
- Monthly income.
- Monthly net cash flow.

## B. Where My Money Goes

- Top spending categories.
- Net personal spending.
- Spending by merchant.
- Food versus shopping versus transport.
- Monthly trends.
- Essential versus discretionary spending.

## C. Monthly Commitments

- Bills.
- Subscriptions.
- Loans.
- BNPL.
- Instalments.
- Credit card payments due.

## D. Credit and Debt

- Outstanding liabilities.
- Credit card float.
- BNPL exposure.
- Monthly debt service.
- Upcoming repayments.

## E. Financial Progress

- Savings trend.
- Cash buffer trend.
- Spending trend.
- Debt trend.
- Financial improvement over time.

## F. Opportunities to Improve

- Highest-impact spending changes.
- Subscriptions to review.
- Upcoming cash-flow pressure.
- Suggested budgets.
- Progress toward financial goals.

Make the dashboard visually balanced, intuitive and easy to understand.

The user should understand their overall financial situation within approximately 30 seconds of opening the application.

---

# 9. AI Financial Coach

Extend the AI Financial Analyst with a financial coaching mode.

The coach must provide supportive, evidence-based, actionable guidance.

It must not be judgmental or patronising.

It must answer questions such as:

- What did I spend the most on this month?
- Why did my expenses increase?
- Am I spending too much on food?
- Which merchants receive most of my money?
- What can I realistically reduce?
- How much could I save by changing my habits?
- Am I overspending compared with my own history?
- Which subscriptions should I review?
- How much should I reserve before payday?
- What is stopping me from building savings?
- Am I making progress compared with three months ago?
- What are the three most useful financial changes I can make next month?

Recommendations must consider:

- Actual disposable income.
- Essential expenses.
- Upcoming bills.
- Debt servicing.
- Existing savings.
- Historical spending.
- Financial goals.
- Reimbursements and pass-through transactions.

Avoid recommending unrealistic savings targets when the user has insufficient cash flow.

Provide explanations, calculations and relevant transaction references.

---

# 10. Monthly Financial Review

Automatically generate a monthly financial review after the relevant statements have been imported and reconciled.

The review must include:

### Financial Summary

- Income received.
- Gross cash inflows and outflows.
- Actual personal spending.
- Net cash flow.
- Debt payments.
- Savings contributions.
- Closing cash position.

### Spending Review

- Top spending categories.
- Top merchants.
- Spending increases.
- Spending decreases.
- Unusual purchases.
- Reimbursements received.

### Commitments Review

- Bills paid.
- Subscriptions charged.
- Loan payments.
- BNPL payments.
- Instalments completed.
- Upcoming obligations.

### Financial Progress

- Changes in available cash.
- Changes in credit dependence.
- Changes in liabilities.
- Changes in savings.
- Comparison with previous months.

### Improvement Opportunities

Provide three to five prioritised, realistic recommendations.

Each recommendation should include:

- Reason.
- Supporting financial data.
- Suggested action.
- Estimated monthly benefit.
- Estimated annual benefit.
- Confidence and assumptions.

Do not claim that the user improved financially if the underlying data is incomplete.

---

# 11. Spending Alerts and Smart Notifications

Implement configurable alerts for:

- Category budgets approaching limits.
- Unusual spending spikes.
- Recurring subscriptions.
- Upcoming large bills.
- Low projected cash balance.
- Spending increases after payday.
- Credit card float growth.
- Excessive new BNPL commitments.
- Missed savings targets.

Notifications must be useful rather than excessive.

Allow the user to configure thresholds and disable individual alert types.

Avoid shaming language.

---

# 12. Data Accuracy and Business Logic

All spending and improvement calculations must use the verified accounting ledger.

The application must distinguish:

- Gross merchant purchases.
- Net personal spending.
- Actual cash outflows.
- Liability repayments.
- Financing costs.
- Reimbursements.
- Pass-through funds.
- Savings transfers.
- Asset purchases.
- One-time exceptional expenses.

Do not treat credit card payments as additional consumption expenses.

Do not treat loan proceeds as earned income.

Do not count EPP/IPP conversions as additional purchases.

Do not count BNPL repayments as repeated consumption expenses.

Do not treat reimbursements as salary.

Do not inflate spending because the user temporarily paid for someone else.

Provide transparent explanations for every calculated financial metric.

---

# 13. Additional Automated Testing

Add tests covering:

1. Gross versus net personal spending.
2. Shared restaurant purchases and reimbursements.
3. Pass-through family funds.
4. Food spending categorisation.
5. Shopping subcategory classification.
6. Recurring subscription detection.
7. Refund-adjusted spending.
8. Credit card purchases versus repayments.
9. BNPL purchases versus instalments.
10. Budget consumption timing.
11. Monthly cash-flow reconciliation.
12. Savings transfers.
13. Partial-month comparisons.
14. Spending trend detection.
15. Recommendation savings calculations.
16. Incomplete statement data.
17. Unusual one-off expenses.
18. Merchant name normalisation.
19. Reimbursement timing across reporting periods.
20. Financial improvement comparisons across multiple months.

Ensure the application does not generate misleading spending insights from incomplete or incorrectly reconciled data.

---

# 14. Final Product Objective

Finsight must become an intelligent personal financial companion that helps the user:

- Understand where money goes.
- Understand what spending is genuinely personal.
- Track income, bills and commitments.
- Monitor loans, BNPL and credit cards.
- Understand credit dependence.
- Forecast monthly cash flow.
- Identify unnecessary financial pressure.
- Build savings.
- Make better spending decisions.
- Measure genuine financial progress.

**The product must not merely record financial history. It must help the user learn from that history and make better decisions about the future.**

Use Anthropic Claude for intelligent document interpretation, transaction understanding and natural-language explanations.

Use deterministic accounting and calculation engines for all financial figures.

Integrate these requirements into the existing application architecture, database schema, dashboard, analytics engine, AI assistant and phased development roadmap.

Do not create a disconnected module. Financial wellness and spending intelligence must be central parts of the application.