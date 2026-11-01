"""Universal debt repayment calendar (FR-REC-04/06/07, FR-COM-19, FR-CC-14).

Reads commitment occurrences (loans, BNPL, bills) and card payables. It never writes anything.
- A card shows ONE line per statement: the actual remaining minimum (+ optional rest) or, with no statement yet, the
  estimated minimum. EPP/IPP/BTP/ABC instalments are inside that line and are never listed again as cash.
- Items paid by card or deducted from salary are memo lines: they don't need bank cash on their date.
- Statuses: confirmed (contract/statement figure) - estimated - minimum - optional - paid - overdue.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import CreditCardProfile, FinancialAccount
from finsight.cards import service as cards
from finsight.cards.credit_float import next_salary
from finsight.cards.minimum import estimate_minimum, next_statement_date
from finsight.cards.models import CardCycle
from finsight.commitments import service as commitments
from finsight.commitments.models import Commitment, CommitmentOccurrence
from finsight.commitments.service import _add_months
from finsight.core.money import ZERO
from finsight.reports.service import position

KIND_GROUP = {
    "bank_financing": "loan",
    "non_bank_financing": "loan",
    "payroll_deduction": "loan",
    "bnpl_plan": "bnpl",
    "card_instalment": "card",
    "subscription": "bill",
    "recurring_bill": "bill",
    "insurance": "bill",
    "other_scheduled": "bill",
}
REQUIRED = ("confirmed", "estimated", "minimum", "overdue")


def _occurrence_items(db: Session, today: date, end: date) -> list[dict]:
    items = []
    q = (
        select(CommitmentOccurrence, Commitment)
        .join(Commitment)
        .where(
            Commitment.status == "active",
            CommitmentOccurrence.due_date <= end,
            CommitmentOccurrence.status.in_(("expected", "partially_paid", "overdue", "matched")),
        )
        .order_by(CommitmentOccurrence.due_date)
    )
    for o, c in db.execute(q):
        if c.kind == "card_instalment":
            continue  # inside the card payable, never a separate line (FR-CC-14)
        if o.status == "matched":
            continue
        memo = None
        if c.settlement_path == "via_card":
            memo = "Charged to a card: paid when you pay the card bill."
        elif c.settlement_path == "payroll_deduction":
            memo = "Deducted from your salary."
        overdue = o.due_date < today
        status = "overdue" if overdue else ("estimated" if o.amount_basis == "estimate" else "confirmed")
        items.append(
            {
                "date": o.due_date.isoformat(),
                "group": KIND_GROUP.get(c.kind, "bill"),
                "label": c.label,
                "amount": o.expected_amount or ZERO,
                "status": status,
                "source": "commitment",
                "commitment_id": str(c.id),
                "cash": memo is None,
                "memo": memo,
                "sequence": f"{o.sequence_no}/{o.sequence_total}" if o.sequence_no else None,
            }
        )
    return items


def _card_items(db: Session, today: date, end: date) -> tuple[list[dict], list[dict]]:
    items, inside = [], []
    for card in db.scalars(
        select(FinancialAccount).where(FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False))
    ):
        latest = db.scalar(
            select(CardCycle)
            .where(CardCycle.card_account_id == card.id)
            .order_by(CardCycle.statement_date.desc())
            .limit(1)
        )
        ref = today - timedelta(days=1)
        if latest is not None:
            st = cards.cycle_status(db, latest, today)
            if st["remaining_due"] > ZERO:
                due = latest.due_date
                overdue = due < today
                if st["remaining_minimum_due"] > ZERO:
                    items.append(
                        {
                            "date": due.isoformat(),
                            "group": "card",
                            "label": f"{card.nickname}: minimum due",
                            "amount": st["remaining_minimum_due"],
                            "status": "overdue" if overdue else "minimum",
                            "source": "statement" if latest.verified else "entered",
                            "cash": True,
                            "memo": None,
                            "includes_instalments": True,
                        }
                    )
                rest = st["remaining_due"] - st["remaining_minimum_due"]
                if rest > ZERO:
                    items.append(
                        {
                            "date": due.isoformat(),
                            "group": "card",
                            "label": f"{card.nickname}: rest of statement balance",
                            "amount": rest,
                            "status": "optional",
                            "source": "statement",
                            "cash": True,
                            "memo": "Optional: paying only the minimum leaves a balance that attracts charges.",
                        }
                    )
            from finsight.instalments.service import cycle_instalments

            for i in cycle_instalments(db, latest):
                inside.append({**i, "card": card.nickname, "note": "Inside this statement's balance and minimum."})
            ref = max(ref, latest.statement_date)
        nxt = next_statement_date(db, card, ref)
        profile = db.get(CreditCardProfile, card.id)
        if nxt is not None and profile and profile.due_day:
            due = _add_months(nxt, 0, profile.due_day)
            if due <= nxt:
                due = _add_months(nxt, 1, profile.due_day)
            if due <= end:
                est = estimate_minimum(db, card, today, nxt)
                if est["available"] and est["amount"] > ZERO:
                    items.append(
                        {
                            "date": due.isoformat(),
                            "group": "card",
                            "label": f"{card.nickname}: minimum (Estimate)",
                            "amount": est["amount"],
                            "status": "estimated",
                            "source": "estimate",
                            "cash": True,
                            "memo": est["note"],
                            "includes_instalments": True,
                        }
                    )
                for i in est.get("instalments_included", []) if est["available"] else []:
                    inside.append({**i, "card": card.nickname, "note": "Inside the estimated minimum above."})
    return items, inside


def calendar(db: Session, today: date, days: int = 60) -> dict:
    end = today + timedelta(days=days)
    items = _occurrence_items(db, today, end)
    c_items, inside = _card_items(db, today, end)
    items = [i for i in items + c_items if i["status"] == "overdue" or date.fromisoformat(i["date"]) <= end]
    items.sort(key=lambda i: (i["date"], i["label"]))
    cash_items = [i for i in items if i["cash"] and i["status"] in REQUIRED]
    daily: dict[str, Decimal] = defaultdict(lambda: ZERO)
    weekly: dict[str, Decimal] = defaultdict(lambda: ZERO)
    monthly: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for i in cash_items:
        d = date.fromisoformat(i["date"])
        if d < today:
            continue
        daily[i["date"]] += i["amount"]
        weekly[(d - timedelta(days=d.weekday())).isoformat()] += i["amount"]
        monthly[d.strftime("%Y-%m")] += i["amount"]
    overdue = sum((i["amount"] for i in items if i["status"] == "overdue" and i["cash"]), ZERO)
    sal = next_salary(db, today)
    spendable = position(db, today)["spendable_cash"]
    payday = date.fromisoformat(sal["next_payday"]) if sal["next_payday"] else None
    horizon_end = payday if payday and payday <= end else end
    needed_before_salary = sum(
        (i["amount"] for i in cash_items if i["status"] == "overdue" or date.fromisoformat(i["date"]) <= horizon_end),
        ZERO,
    )
    running, shortfalls = spendable, []
    for i in cash_items:
        d = date.fromisoformat(i["date"])
        if d > horizon_end and i["status"] != "overdue":
            break
        running -= i["amount"]
        if running < ZERO:
            shortfalls.append({"date": i["date"], "label": i["label"], "cash_after": running})
    summary = commitments.summary(db, today)
    return {
        "as_of": today.isoformat(),
        "days": days,
        "items": items,
        "totals": {
            "daily": dict(daily),
            "weekly": dict(weekly),
            "monthly": dict(monthly),
            "required_in_period": sum((i["amount"] for i in cash_items if i["date"] >= today.isoformat()), ZERO),
            "optional_in_period": sum((i["amount"] for i in items if i["status"] == "optional"), ZERO),
        },
        "overdue": overdue,
        "next_salary": {**sal, "note": "Expected net cash salary, never gross."},
        "cash": {
            "spendable_now": spendable,
            "required_before_next_salary": needed_before_salary,
            "after_payments": spendable - needed_before_salary,
            "shortfall": max(ZERO, needed_before_salary - spendable),
            "through": horizon_end.isoformat(),
            "shortfalls": shortfalls,
        },
        "inside_card_payable": inside,
        "monthly_commitments": {
            "totals": summary["monthly_totals"],
            "total": summary["total_monthly"],
            "annual_as_monthly": [
                {
                    "label": i["label"],
                    "monthly_equivalent": i["monthly_equivalent"],
                    "actual_amount": i["expected_amount"],
                    "actual_cash_date": i["next_due"]["date"] if i["next_due"] else None,
                }
                for i in summary["items"]
                if i["cadence"] == "annual"
            ],
            "note": "Annual items are averaged per month for planning; the cash leaves on the actual date.",
        },
        "legend": {
            "confirmed": "contract or statement figure",
            "estimated": "estimate, replaced when the real figure arrives",
            "minimum": "statement minimum still unpaid",
            "optional": "above the minimum",
            "overdue": "past its due date and unpaid",
        },
    }
