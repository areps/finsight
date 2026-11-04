# Finsight — Phase 5b report (budgets, goals, alerts, reviews, what-if)

| | |
|---|---|
| Decision | **G2 conditionally closed by the owner 2026-11-04** (approve with changes). **G3 not recorded**: owner acceptance pending, as for 5a. |
| Verification | `make verify` on `069a0dd`: **all checks passed**. 303 backend tests (Hypothesis at 100, 5 min 6 s); UAT 52/52; money modules 95% (gate ≥95%, now including `budgets/` and `forecast/`). Evidence: `docs/qa/evidence/phase-5b/`. |
| Hands-on | `docs/qa/phase-5b-uat-checklist.md` |

## Owner clarifications: evidence

| Item | Result | Test |
|---|---|---|
| Three goals requesting RM800 / RM600 / RM300 against RM1,000 | Trip **470.58**, Laptop **352.94**, Car tax **176.48** (takes the remaining sen); total **1,000.00 exactly**; explicit over-allocation warning | `test_goals_sharing_one_account_never_double_count` |
| Savings account + set-aside money in the same account | Bank RM5,000 with RM1,000 set aside: the set-aside goal gets RM1,000, the account goal gets the free RM4,000. Total 5,000, never 6,000. Unresolved money counts towards no goal. *(Gap found and fixed in `f4b176e`.)* | `test_account_goal_and_set_aside_goal_never_share_the_same_cash` |
| 0% discretionary cut | Valid. Equals the baseline exactly; no history needed; nothing persisted (full-DB fingerprint) | `test_zero_percent_cut_is_exactly_the_baseline_and_saves_nothing` |
| Goals and net worth | Unchanged by goals, earmarks and own-account transfers (unresolved money stays provisional, as before) | the goal tests above |

## Defects found and fixed in 5b

- **Sidebar didn't scroll:** with 22 entries, "Log out" fell off a 900 px window.
- **0% cut:** silently became 20%. It is now a valid baseline.
- **Goals double-counted shared cash:** goals on the same account, or an account goal alongside set-aside money, counted it twice.
- **Busy-machine UAT timeouts:** handled by longer waits. The assertions are unchanged.

## Tracked limitations (not built in 5b; owner decides when)

- **FR-BUD-01:** only category and subcategory budgets, per calendar month or salary cycle. Not built: weekly budgets, merchant budgets and sinking funds.
- **FR-SPEND-06:** behaviour detection is not built (high categories, rising trends, frequent small purchases, weekday/weekend).
- **FR-CF-13:** no "stop using cards today" scenario. Built: pay in full, minimum only, cancel commitments, extra to debt, cut discretionary.
- **FR-ALERT-03:** alerts are in-app only, which matches the SRS.
- **Phase 3/4 items unchanged and still open:** C-34-2 (matching) and C-34-7 (refinancing / repricing / early settlement).
