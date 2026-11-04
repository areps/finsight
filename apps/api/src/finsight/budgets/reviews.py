"""Phase 5b reviews (FR-REV-01/02, FR-PER-05): monthly, quarterly and yearly.

Figures come from your records (labelled **Actual**). Records are **complete** for an account only when posted
statements cover the whole period; otherwise the account is listed as incomplete and the review says the picture
may be partial. A comparison with the previous period (and any "improved" wording) is only made when both periods
are complete (FR-REV-02). Suggestions are rule-based, specific and non-judgemental."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.core.errors import Unprocessable
from finsight.core.money import ZERO


def bounds(kind: str, ref: date) -> tuple[date, date]:
    if kind == "month":
        return ref.replace(day=1), ref.replace(day=calendar.monthrange(ref.year, ref.month)[1])
    if kind == "quarter":
        q0 = (ref.month - 1) // 3 * 3 + 1
        end_m = q0 + 2
        return date(ref.year, q0, 1), date(ref.year, end_m, calendar.monthrange(ref.year, end_m)[1])
    if kind == "year":
        return date(ref.year, 1, 1), date(ref.year, 12, 31)
    raise Unprocessable("review_kind_invalid", "A review is for a month, quarter or year.")


def previous(kind: str, start: date) -> date:
    return start - timedelta(days=1)


def coverage(db: Session, start: date, end: date) -> list[dict]:
    """Per statement-type account: do posted statements cover [start, end]?"""
    from finsight.accounts.models import FinancialAccount
    from finsight.imports.completeness import STATEMENT_KINDS
    from finsight.imports.models import Statement

    out = []
    for fa in db.scalars(
        select(FinancialAccount).where(FinancialAccount.archived.is_(False), FinancialAccount.kind.in_(STATEMENT_KINDS))
    ):
        spans = sorted(
            (s.period_start or s.period_end, s.period_end)
            for s in db.scalars(
                select(Statement).where(
                    Statement.financial_account_id == fa.id,
                    Statement.status == "posted",
                    Statement.period_end.is_not(None),
                )
            )
        )
        cursor = start
        for a, b in spans:
            if a <= cursor + timedelta(days=1) and b >= cursor:
                cursor = max(cursor, b)
        out.append({"account": fa.nickname, "complete": cursor >= end})
    return out


def review(db: Session, kind: str, ref: date, today: date) -> dict:
    from finsight.budgets.service import budgets, goals
    from finsight.reports.service import period_report

    start, end = bounds(kind, ref)
    if start > today:
        raise Unprocessable("review_future", "That period hasn't started yet.")
    partial = end >= today
    r = period_report(db, start, min(end, today))
    cov = coverage(db, start, min(end, today))
    incomplete = [c["account"] for c in cov if not c["complete"]]
    complete = not incomplete and not partial
    income = r["income"]["take_home"] + r["income"]["other_income"]
    spending = r["personal_spending_total"]
    saved = income - spending - r["financing_costs_total"]
    actual = {
        "label": "Actual (from your records)",
        "take_home_pay": r["income"]["take_home"],
        "other_income": r["income"]["other_income"],
        "personal_spending": spending,
        "financing_costs": r["financing_costs_total"],
        "debt_payments": r["debt_service_total"],
        "saved": saved,
        "saving_rate_pct": (saved * 100 / income).quantize(Decimal("0.1")) if income > ZERO else None,
        "top_categories": r["personal_spending_by_category"][:5],
        "salary_not_yet_received": r["income"]["net_unverified"],
    }
    comparison = None
    pstart, pend = bounds(kind, previous(kind, start))
    pcov = coverage(db, pstart, pend)
    if complete and all(c["complete"] for c in pcov):
        p = period_report(db, pstart, pend)
        prev_spend = p["personal_spending_total"]
        comparison = {
            "previous_period": {"start": pstart.isoformat(), "end": pend.isoformat()},
            "personal_spending_change": spending - prev_spend,
            "by_category_change": _cat_change(r, p),
        }
    tips = _suggestions(db, actual, comparison, today)
    return {
        "kind": kind,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "status": "complete" if complete else "incomplete",
        "partial_period": partial,
        "incomplete_accounts": incomplete,
        "completeness_note": None
        if complete
        else (
            ("This period isn't over yet. " if partial else "")
            + (f"No statements cover the whole period for: {', '.join(incomplete)}. " if incomplete else "")
            + "Figures are what Finsight has recorded so far — the picture may be partial."
        ),
        "actual": actual,
        "comparison": comparison,
        "comparison_note": None
        if comparison
        else "Not compared with the previous period: one of them has incomplete "
        "records, so a change could be missing data rather than a real change.",
        "budgets": [
            b for b in budgets(db, min(end, today)) if not b.get("unavailable") and b["period_kind"] == "calendar"
        ]
        if kind == "month"
        else [],
        "goals": goals(db, today),
        "suggestions": tips,
    }


def _cat_change(r: dict, p: dict) -> list[dict]:
    cur = {c["code"]: (c["name"], c["amount"]) for c in r["personal_spending_by_category"]}
    prev = {c["code"]: c["amount"] for c in p["personal_spending_by_category"]}
    rows = [{"code": k, "name": n, "change": a - prev.get(k, ZERO)} for k, (n, a) in cur.items()]
    return sorted(rows, key=lambda x: -abs(x["change"]))[:5]


def _suggestions(db: Session, actual: dict, comparison: dict | None, today: date) -> list[str]:
    from finsight.commitments.service import summary

    out = []
    if comparison:
        up = [c for c in comparison["by_category_change"] if c["change"] > ZERO]
        if up:
            out.append(f"{up[0]['name']} rose by RM{up[0]['change']} compared with the previous period.")
    if actual["top_categories"]:
        t = actual["top_categories"][0]
        out.append(f"Your biggest category was {t['name']} at RM{t['amount']}.")
    subs = [i for i in summary(db, today)["items"] if i.get("kind") == "subscription"]
    if subs:
        total = sum((i["monthly_equivalent"] or ZERO for i in subs), ZERO)
        out.append(f"You have {len(subs)} subscriptions costing about RM{total} a month — worth a quick check.")
    if actual["financing_costs"] > ZERO:
        out.append(f"You paid RM{actual['financing_costs']} in interest, profit and fees.")
    if actual["salary_not_yet_received"] > ZERO:
        out.append(
            "Some salary is recorded but not yet matched to a bank deposit — import the bank statement to confirm it."
        )
    return out[:5]
