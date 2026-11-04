"""Phase 5b budgets and savings goals (FR-BUD-01..04, FR-SAV-01). Read-only over the ledger; nothing posts.

Budget spending = your **personal spending** as the ledger records it: expense postings in spending categories,
which already hold only your share of a shared purchase, are reduced by refunds, and are never touched by
reimbursements, card repayments, eWallet reloads, own-account transfers or BNPL settlements (confirmed
own-account links are neutralised in the ledger). Card / BNPL / EPP purchases count once, on the purchase date
(FR-BUD-04). Spending linked to a commitment (subscriptions, bills) is shown as "committed" so it stays
distinguishable from discretionary spending."""

import calendar
import statistics
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.budgets.models import Budget, SavingsGoal
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import CENT, ZERO
from finsight.ledger.chart import CHART

SPENDING = {c: (name, parent, leaf) for c, name, _, parent, leaf, _, grp in CHART if grp == "spending"}
PARENTS = {c for c, (_, _, leaf) in SPENDING.items() if not leaf}


def category_name(code: str) -> str:
    return SPENDING[code][0] if code in SPENDING else code


def _codes(code: str) -> set[str]:
    """A category and its subcategories."""
    if code not in SPENDING:
        raise Unprocessable("category_invalid", "Choose a spending category.")
    return {code} | {c for c, (_, parent, _) in SPENDING.items() if parent == code}


# ================================================================== periods
def period_bounds(db: Session, kind: str, on: date) -> tuple[date, date]:
    if kind == "calendar":
        return on.replace(day=1), on.replace(day=calendar.monthrange(on.year, on.month)[1])
    if kind != "salary_cycle":
        raise Unprocessable("period_invalid", "A budget period is a calendar month or a salary cycle.")
    from finsight.income.models import IncomeSource

    src = db.scalar(
        select(IncomeSource)
        .where(IncomeSource.kind == "salary", IncomeSource.archived.is_(False), IncomeSource.payday_rule.is_not(None))
        .limit(1)
    )
    day = (src.payday_rule or {}).get("day") if src else None
    if not day:
        raise Conflict("payday_unknown", "Set your payday (Income) to use salary-cycle budgets.")

    def on_day(y, m):
        return date(y, m, min(day, calendar.monthrange(y, m)[1]))

    start = on_day(on.year, on.month)
    if start > on:
        y, m = (on.year - 1, 12) if on.month == 1 else (on.year, on.month - 1)
        start = on_day(y, m)
    y, m = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    return start, on_day(y, m) - timedelta(days=1)


# ================================================================== personal spending by category
def personal_spending(db: Session, start: date, end: date) -> dict[str, dict[str, Decimal]]:
    """{leaf code: {"total": net personal, "committed": part linked to a commitment}} for [start, end]."""
    from finsight.commitments.models import CommitmentPaymentLink
    from finsight.ledger.models import Journal, LedgerAccount, Posting

    rows = db.execute(
        select(LedgerAccount.code, Posting.event_id, func.sum(Posting.amount))
        .join(Posting, Posting.ledger_account_id == LedgerAccount.id)
        .join(Journal, Journal.id == Posting.journal_id)
        .where(LedgerAccount.report_group == "spending", Journal.effective_date.between(start, end))
        .group_by(LedgerAccount.code, Posting.event_id)
    ).all()
    committed_events = {
        e
        for (e,) in db.execute(
            select(Posting.event_id).join(CommitmentPaymentLink, CommitmentPaymentLink.posting_id == Posting.id)
        )
        if e is not None
    }
    out: dict[str, dict[str, Decimal]] = {}
    for code, ev, amt in rows:
        amt = Decimal(amt)
        if amt == ZERO:
            continue
        d = out.setdefault(code, {"total": ZERO, "committed": ZERO})
        d["total"] += amt
        if ev in committed_events:
            d["committed"] += amt
    return out


# ================================================================== budgets
def set_budget(db: Session, *, category_code: str, amount: Decimal, period_kind: str = "calendar") -> Budget:
    _codes(category_code)
    if period_kind not in ("calendar", "salary_cycle"):
        raise Unprocessable("period_invalid", "A budget period is a calendar month or a salary cycle.")
    if amount <= ZERO or amount != amount.quantize(CENT):
        raise Unprocessable("amount_invalid", "A budget is an amount above RM0 with at most 2 decimals.")
    b = db.scalar(select(Budget).where(Budget.category_code == category_code, Budget.period_kind == period_kind))
    if b is None:
        b = Budget(category_code=category_code, period_kind=period_kind, amount=amount)
        db.add(b)
    else:
        b.amount = amount
    db.flush()
    return b


def delete_budget(db: Session, bid: uuid.UUID) -> None:
    b = db.get(Budget, bid)
    if b is None:
        raise NotFound("budget_not_found", "That budget doesn't exist.")
    db.delete(b)
    db.flush()


def budget_status(db: Session, b: Budget, today: date) -> dict:
    start, end = period_bounds(db, b.period_kind, today)
    spent_by = personal_spending(db, start, min(end, today))
    codes = _codes(b.category_code)
    spent = sum((v["total"] for c, v in spent_by.items() if c in codes), ZERO)
    committed = sum((v["committed"] for c, v in spent_by.items() if c in codes), ZERO)
    days, elapsed = (end - start).days + 1, (min(today, end) - start).days + 1
    projected = (spent * days / elapsed).quantize(CENT) if elapsed >= 3 and today <= end else None
    return {
        "id": str(b.id),
        "category_code": b.category_code,
        "category": category_name(b.category_code),
        "includes_subcategories": b.category_code in PARENTS,
        "period_kind": b.period_kind,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "budget": b.amount,
        "spent": spent,
        "committed": committed,
        "discretionary": spent - committed,
        "remaining": b.amount - spent,
        "pct": (spent * 100 / b.amount).quantize(Decimal("0.1")),
        "projected_period_end": projected,
        "projected_label": "Estimate (at your pace so far)" if projected is not None else None,
        "overspent": spent > b.amount,
        "subcategories": [
            {"code": c, "name": category_name(c), "spent": v["total"]}
            for c, v in sorted(spent_by.items())
            if c in codes and c != b.category_code
        ],
    }


def budgets(db: Session, today: date) -> list[dict]:
    out = []
    for b in db.scalars(select(Budget).order_by(Budget.period_kind, Budget.category_code)):
        try:
            out.append(budget_status(db, b, today))
        except Conflict as e:  # salary-cycle budget without a payday
            out.append(
                {
                    "id": str(b.id),
                    "category_code": b.category_code,
                    "category": category_name(b.category_code),
                    "period_kind": b.period_kind,
                    "budget": b.amount,
                    "unavailable": e.detail,
                }
            )
    return out


def _complete_months(today: date, n: int = 3) -> list[tuple[date, date]]:
    out, y, m = [], today.year, today.month
    for _ in range(n):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        out.append((date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])))
    return list(reversed(out))


def suggestions(db: Session, today: date) -> dict:
    """FR-BUD-02: median of your own spending per category over the last 3 complete, tracked months. You confirm;
    no ratios are imposed."""
    from finsight.ledger.models import Journal

    first = db.scalar(select(func.min(Journal.effective_date)))
    months = _complete_months(today)
    if first is None or first > months[0][0]:
        return {"available": False, "reason": "Needs 3 complete months recorded in Finsight.", "items": []}
    per = [personal_spending(db, s, e) for s, e in months]
    out = []
    for parent in sorted(PARENTS):
        codes = _codes(parent)
        vals = [sum((v["total"] for c, v in m.items() if c in codes), ZERO) for m in per]
        if any(vals):
            med = Decimal(statistics.median(vals)).quantize(Decimal("1"), rounding="ROUND_CEILING")
            out.append(
                {
                    "category_code": parent,
                    "category": category_name(parent),
                    "months": [str(v) for v in vals],
                    "suggested": max(med, Decimal("1")),
                }
            )
    return {"available": True, "basis": "Median of " + ", ".join(s.strftime("%b %Y") for s, _ in months), "items": out}


# ================================================================== savings goals
def create_goal(
    db: Session,
    *,
    name: str,
    target_amount: Decimal,
    target_date: date | None = None,
    fund_id: uuid.UUID | None = None,
    account_id: uuid.UUID | None = None,
    allocated_amount: Decimal | None = None,
) -> SavingsGoal:
    from finsight.accounts.models import FinancialAccount
    from finsight.ledger.models import Fund

    if not name.strip():
        raise Unprocessable("name_required", "Name the goal.")
    if target_amount <= ZERO:
        raise Unprocessable("amount_invalid", "The target is above RM0.")
    if (fund_id is None) == (account_id is None):
        raise Unprocessable("goal_link_required", "Link the goal to money you set aside, or to a savings account.")
    if fund_id is not None:
        f = db.get(Fund, fund_id)
        if f is None or f.kind != "owned_earmark":
            raise Unprocessable("fund_invalid", "Choose money you've set aside for yourself.")
    if account_id is not None:
        a = db.get(FinancialAccount, account_id)
        if a is None or not a.is_liquid:
            raise Unprocessable("account_invalid", "Choose a bank, cash or eWallet account.")
    if allocated_amount is not None and allocated_amount <= ZERO:
        raise Unprocessable(
            "allocation_invalid", "An allocation is above RM0 (or leave it empty to share what's left)."
        )
    g = SavingsGoal(
        name=name.strip(),
        target_amount=target_amount,
        target_date=target_date,
        fund_id=fund_id,
        account_id=account_id,
        allocated_amount=allocated_amount,
    )
    db.add(g)
    db.flush()
    return g


def _moved_in(db: Session, g: SavingsGoal, start: date, end: date) -> Decimal:
    """Money moved into the goal's account/earmark in [start, end] (net)."""
    from finsight.accounts.models import FinancialAccount
    from finsight.ledger.models import Journal, Posting

    q = (
        select(func.coalesce(func.sum(Posting.amount), 0))
        .join(Journal)
        .where(Journal.effective_date.between(start, end))
    )
    if g.fund_id:
        q = q.where(Posting.fund_id == g.fund_id)
    else:
        q = q.where(Posting.ledger_account_id == db.get(FinancialAccount, g.account_id).ledger_account_id)
    return Decimal(db.scalar(q) or 0)


def _funding(db: Session, g: SavingsGoal) -> dict:
    """How much of the linked money funds THIS goal. Goals sharing one account / set-aside pot never count the same
    ringgit twice: allocated goals get their allocation, unallocated goals share what's left equally, and the total
    funded never exceeds what is there. Over-allocation is shown with an explicit warning (funding scaled down)."""
    from finsight.accounts.models import FinancialAccount
    from finsight.accounts.service import account_balance
    from finsight.ledger import service as ledger

    if g.fund_id:
        available = ledger.fund_cash(db, g.fund_id)
        sibs = list(
            db.scalars(
                select(SavingsGoal)
                .where(SavingsGoal.status == "active", SavingsGoal.fund_id == g.fund_id)
                .order_by(SavingsGoal.created_at, SavingsGoal.id)
            )
        )
        source = "this set-aside money"
    else:
        acct = db.get(FinancialAccount, g.account_id)
        from finsight.ledger.models import Posting

        # only the account's free money: anything set aside, held for others or of unresolved ownership in this
        # account is fund-tagged and belongs to its own fund (and any goal on it), so it's never counted twice
        tagged = Decimal(
            db.scalar(
                select(func.coalesce(func.sum(Posting.amount), 0)).where(
                    Posting.ledger_account_id == acct.ledger_account_id, Posting.fund_id.is_not(None)
                )
            )
            or 0
        )
        available = account_balance(db, acct) - tagged
        sibs = list(
            db.scalars(
                select(SavingsGoal)
                .where(SavingsGoal.status == "active", SavingsGoal.account_id == g.account_id)
                .order_by(SavingsGoal.created_at, SavingsGoal.id)
            )
        )
        source = acct.nickname
    available = max(ZERO, available)
    if g not in sibs:
        sibs.append(g)
    allocated = [x for x in sibs if x.allocated_amount is not None]
    unallocated = [x for x in sibs if x.allocated_amount is None]
    total_alloc = sum((x.allocated_amount for x in allocated), ZERO)
    funded: dict = {}
    warning = None
    if total_alloc > available:
        left = available
        for i, x in enumerate(allocated):
            share = (
                left
                if i == len(allocated) - 1
                else (x.allocated_amount * available / total_alloc).quantize(CENT, rounding="ROUND_DOWN")
            )
            funded[x.id], left = share, left - share
        for x in unallocated:
            funded[x.id] = ZERO
        warning = (
            f"Your goals on {source} allocate RM{total_alloc}, but only RM{available} is there. Each goal is "
            "shown at its share of what's actually available."
        )
    else:
        for x in allocated:
            funded[x.id] = x.allocated_amount
        rest = available - total_alloc
        if unallocated:
            each = (rest / len(unallocated)).quantize(CENT, rounding="ROUND_DOWN")
            for i, x in enumerate(unallocated):
                funded[x.id] = rest - each * (len(unallocated) - 1) if i == 0 else each
    return {
        "funded": funded[g.id],
        "available": available,
        "goals_sharing": len(sibs),
        "warning": warning,
        "total_funded": sum(funded.values(), ZERO),
    }


def goal_status(db: Session, g: SavingsGoal, today: date) -> dict:
    fu = _funding(db, g)
    current = fu["funded"]
    month_start = today.replace(day=1)
    moved = _moved_in(db, g, month_start, today)
    months_left = None
    per_month = None
    if g.target_date and g.target_date > today:
        months_left = max(1, (g.target_date.year - today.year) * 12 + g.target_date.month - today.month)
        per_month = max(ZERO, (g.target_amount - current) / months_left).quantize(CENT)
    return {
        "id": str(g.id),
        "name": g.name,
        "target": g.target_amount,
        "target_date": g.target_date.isoformat() if g.target_date else None,
        "current": current,
        "pct": min(Decimal(100), (current * 100 / g.target_amount)).quantize(Decimal("0.1")),
        "remaining": max(ZERO, g.target_amount - current),
        "needed_per_month": per_month,
        "moved_in_this_month": moved,
        "linked_to": "set-aside money" if g.fund_id else "savings account",
        "allocated_amount": g.allocated_amount,
        "available_in_source": fu["available"],
        "goals_sharing_source": fu["goals_sharing"],
        "warning": fu["warning"],
        "note": "Progress is money already in your own accounts. Moving it between your accounts or setting it "
        "aside doesn't change your net worth — real saving shows in your review as income minus spending.",
    }


def goals(db: Session, today: date) -> list[dict]:
    return [goal_status(db, g, today) for g in db.scalars(select(SavingsGoal).where(SavingsGoal.status == "active"))]


def close_goal(db: Session, gid: uuid.UUID) -> None:
    g = db.get(SavingsGoal, gid)
    if g is None:
        raise NotFound("goal_not_found", "That goal doesn't exist.")
    g.status = "closed"
    db.flush()
