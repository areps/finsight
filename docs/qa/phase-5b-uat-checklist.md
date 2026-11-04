# Phase 5b hands-on check: budgets, goals, alerts, reviews, what-if

About 20 minutes at http://localhost:3000. Use your real figures where you can.

| # | Do this | It's right if |
|---|---|---|
| 1 | **Budgets & goals**: add Food & drink RM800 for the calendar month | "Spent" matches **your share** of food this month. Coffee split with friends counts only your part. Card repayments, TNG reloads, transfers, paybacks and BNPL instalments add nothing. |
| 2 | Add a budget for one subcategory (e.g. Groceries) | It counts only groceries. The Food & drink budget still includes it. |
| 3 | Switch a budget to **Payday to payday** | The period runs from your payday to the day before the next one. If no payday is set, it says so. |
| 4 | Look at "Commitments (bills, subscriptions)" vs "Everything else" | Bills linked to a commitment (e.g. Netflix) are shown apart from day-to-day spending. |
| 5 | Check the suggestions under "Add or change a budget" | They come from your own last 3 months. They aren't shown if you have fewer than 3 complete months. |
| 6 | Create a **savings goal** on your savings account, or on money you've set aside | Progress = money already there. Net worth on the home screen **doesn't change** when you create it, earmark, or move money between your own accounts. |
| 7 | **Home → Heads up**: overspend a small budget | One alert. Dismiss it and reload: it stays gone while nothing changes. Spend more: it comes back once, as "over budget". |
| 8 | Look for card-due, upcoming-bill, shortfall and "check whether it was paid" alerts | They match what's actually due and what's past due. Wording is neutral. |
| 9 | **Reviews** → last month | Figures say "Actual (from your records)". If an account has no statements covering the month, it says **Incomplete records** and doesn't compare with the previous month. |
| 10 | **Forecast → What if… → Pay only card minimums** | Cash kept now vs **card debt left after 60 days** (higher than paying in full). States that interest isn't included and is uncertain. |
| 11 | What if → **Extra to debt RM500** / **Cut discretionary 20%** | Shows the effect only, marked "Simulation — nothing is saved". Nothing appears in your transactions afterwards. |

Still open and tracked (not changed by 5b), with their Phase 5 closure criteria in `docs/qa/phase-3-4-g2-package.md`:
- **Matching:** C-34-2, FR-MATCH-04/05/09. Many-to-one, EPP conversion and split matching aren't built. Spending can be overstated until unmatched transfers are resolved.
- **Refinancing / repricing / early settlement:** C-34-7, FR-LOAN-12/14, AT-44. Loan schedules can be wrong after such events.

Owner acceptance for 5a, 5b and Phase 3/4 stays separate and pending.
