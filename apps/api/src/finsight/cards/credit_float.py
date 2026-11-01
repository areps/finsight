"""Credit float analysis, cash reserved for cards and the optional reimbursement rule (FR-CC-07/08, FR-SHARE-06/07).

A reimbursement raises available cash. It is NOT reserved for the card unless the owner reserves it, or turns on the
optional rule (default off). Reserved cash is a planning record: it never moves money or posts a journal.
"""

import calendar
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.accounts.service import get_account
from finsight.cards import service as cards
from finsight.cards.models import CardCycle
from finsight.cards.models_p4 import CardCashReserve
from finsight.core.errors import NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.settings.service import get_setting
from finsight.transactions.models import EventPortion, TransactionEvent
from finsight.transactions.service import is_event_reversed

RULE_KEY = "reimbursement_reserve_for_card"


def _active(db: Session, card_id: uuid.UUID | None = None, as_of: date | None = None) -> list[CardCashReserve]:
    q = select(CardCashReserve)
    if card_id:
        q = q.where(CardCashReserve.card_account_id == card_id)
    out = []
    for r in db.scalars(q.order_by(CardCashReserve.reserved_on, CardCashReserve.id)):
        if as_of is not None:
            if r.reserved_on > as_of or (r.released_on is not None and r.released_on <= as_of):
                continue
        elif r.released_on is not None:
            continue
        if r.source_event_id and is_event_reversed(db, r.source_event_id):
            continue  # the reimbursement that created this reserve was undone
        out.append(r)
    return out


def reserved_total(db: Session, card_id: uuid.UUID, as_of: date | None = None) -> Decimal:
    return sum((r.amount for r in _active(db, card_id, as_of)), ZERO)


def add_reserve(
    db: Session,
    *,
    card_id: uuid.UUID,
    amount: Decimal,
    on: date,
    from_account_id: uuid.UUID | None = None,
    note: str | None = None,
    source: str = "manual",
    source_event_id: uuid.UUID | None = None,
) -> CardCashReserve:
    card = get_account(db, card_id)
    if card.kind != "credit_card":
        raise Unprocessable("not_card", "Choose a credit card.")
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount must be more than RM0.00.")
    owed = max(ZERO, -ledger.balance(db, card.ledger_account_id, on))
    if reserved_total(db, card.id) + amount > owed:
        raise Unprocessable("reserve_exceeds_balance", f"You owe RM{owed} on this card, so you can't reserve more.")
    if from_account_id:
        src = get_account(db, from_account_id)
        if not src.is_liquid:
            raise Unprocessable("funding_invalid", "Reserve cash held in a bank, cash or eWallet account.")
        free = ledger.balance(db, src.ledger_account_id, free_only=True)
        held = sum((r.amount for r in _active(db) if r.from_account_id == src.id), ZERO)
        if amount > free - held:
            raise Unprocessable("reserve_exceeds_cash", f"Only RM{free - held} of {src.nickname} is free to reserve.")
    r = CardCashReserve(
        card_account_id=card.id,
        from_account_id=from_account_id,
        amount=amount,
        reserved_on=on,
        source=source,
        source_event_id=source_event_id,
        note=note,
    )
    db.add(r)
    db.flush()
    return r


def release_reserve(db: Session, reserve_id: uuid.UUID, on: date) -> CardCashReserve:
    r = db.get(CardCashReserve, reserve_id)
    if r is None:
        raise NotFound("reserve_not_found", "That reserve doesn't exist.")
    if r.released_on is None:
        r.released_on = max(on, r.reserved_on)
        db.flush()
    return r


def apply_reimbursement_rule(db: Session, ev: TransactionEvent, plan: list[tuple[EventPortion, Decimal]]) -> list:
    """FR-SHARE-07 (default off): reserve a payback for the card that paid the original purchase."""
    if not get_setting(db, RULE_KEY):
        return []
    made = []
    by_card: dict[uuid.UUID, Decimal] = {}
    for portion, amt in plan:
        origin = db.get(TransactionEvent, portion.event_id)
        fa = db.get(FinancialAccount, origin.payment_account_id) if origin and origin.payment_account_id else None
        if fa is not None and fa.kind == "credit_card":
            by_card[fa.id] = by_card.get(fa.id, ZERO) + amt
    for card_id, amt in by_card.items():
        card = db.get(FinancialAccount, card_id)
        room = max(ZERO, -ledger.balance(db, card.ledger_account_id, ev.effective_date)) - reserved_total(db, card_id)
        take = min(amt, room)
        if take > ZERO:
            made.append(
                add_reserve(
                    db,
                    card_id=card_id,
                    amount=take,
                    on=ev.effective_date,
                    from_account_id=ev.payment_account_id,
                    note="Reserved by your reimbursement rule",
                    source="rule",
                    source_event_id=ev.id,
                )
            )
    return made


def reimbursements_received(db: Session, start: date, end: date) -> Decimal:
    total = ZERO
    for ev in db.scalars(
        select(TransactionEvent).where(
            TransactionEvent.kind == "reimbursement_received",
            TransactionEvent.effective_date >= start,
            TransactionEvent.effective_date <= end,
        )
    ):
        if not is_event_reversed(db, ev.id):
            total += ev.gross_amount
    return total


def _month_ends(today: date, n: int) -> list[date]:
    out = []
    y, m = today.year, today.month
    for _ in range(n):
        last = date(y, m, calendar.monthrange(y, m)[1])
        out.append(min(last, today))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def next_salary(db: Session, today: date) -> dict:
    from finsight.income.models import IncomeRecord, IncomeSource

    rec = db.execute(
        select(IncomeRecord, IncomeSource)
        .join(IncomeSource, IncomeSource.id == IncomeRecord.income_source_id)
        .where(IncomeSource.kind == "salary", IncomeSource.archived.is_(False), IncomeRecord.net_amount > 0)
        .order_by(IncomeRecord.pay_period_end.desc())
        .limit(1)
    ).first()
    if rec is None:
        return {"expected_net": None, "basis": None, "next_payday": None}
    r, src = rec
    day = (src.payday_rule or {}).get("day")
    nxt = None
    if day:
        y, m = today.year, today.month
        cand = date(y, m, min(day, calendar.monthrange(y, m)[1]))
        if cand < today:
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
            cand = date(y, m, min(day, calendar.monthrange(y, m)[1]))
        nxt = cand
    return {
        "expected_net": r.net_amount,
        "basis": f"Last recorded net pay ({src.name}, {r.pay_period_end.isoformat()}). Net cash, not gross.",
        "next_payday": nxt.isoformat() if nxt else None,
    }


def credit_float(db: Session, today: date) -> dict:
    from finsight.reports.service import position

    cards_out, owed_total, reserved_total_ = [], ZERO, ZERO
    for fa in db.scalars(
        select(FinancialAccount).where(FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False))
    ):
        owed = max(ZERO, -ledger.balance(db, fa.ledger_account_id, today))
        res = min(owed, reserved_total(db, fa.id))
        latest = db.scalar(
            select(CardCycle)
            .where(CardCycle.card_account_id == fa.id)
            .order_by(CardCycle.statement_date.desc())
            .limit(1)
        )
        paid_full = None
        if latest is not None:
            paid_full = cards.cycle_status(db, latest, today)["remaining_due"] == ZERO
        cards_out.append(
            {
                "card_id": str(fa.id),
                "nickname": fa.nickname,
                "outstanding": owed,
                "cash_reserved": res,
                "unfunded": owed - res,
                "pct_backed_by_cash": (res / owed * 100).quantize(Decimal("0.1")) if owed else None,
                "last_statement_paid_in_full": paid_full,
            }
        )
        owed_total += owed
        reserved_total_ += res
    unfunded = owed_total - reserved_total_
    sal = next_salary(db, today)
    pos = position(db, today)
    trend = []
    for d in _month_ends(today, 6):
        o = sum(
            (
                max(ZERO, -ledger.balance(db, fa.ledger_account_id, d))
                for fa in db.scalars(select(FinancialAccount).where(FinancialAccount.kind == "credit_card"))
            ),
            ZERO,
        )
        r = sum((x.amount for x in _active(db, as_of=d)), ZERO)
        trend.append({"as_of": d.isoformat(), "outstanding": o, "reserved": min(o, r), "unfunded": o - min(o, r)})
    month_start = today.replace(day=1)
    paid_all = all(c["last_statement_paid_in_full"] for c in cards_out if c["last_statement_paid_in_full"] is not None)
    if unfunded > ZERO:
        verdict = f"RM{unfunded} of card spending is not backed by cash you have set aside." + (
            " Paying the statement in full does not change this." if paid_all and cards_out else ""
        )
    else:
        verdict = "All card spending is backed by cash you have set aside."
    return {
        "as_of": today.isoformat(),
        "outstanding_card_spending": owed_total,
        "cash_reserved_for_cards": reserved_total_,
        "unfunded_exposure": unfunded,
        "pct_backed_by_cash": (reserved_total_ / owed_total * 100).quantize(Decimal("0.1")) if owed_total else None,
        "pct_of_next_salary_needed": (unfunded / sal["expected_net"] * 100).quantize(Decimal("0.1"))
        if sal["expected_net"]
        else None,
        "next_salary": sal,
        "spendable_cash": pos["spendable_cash"],
        "reimbursements_received_this_month": reimbursements_received(db, month_start, today),
        "reimbursement_rule_on": bool(get_setting(db, RULE_KEY)),
        "cards": cards_out,
        "trend": trend,
        "health": {
            "verdict": verdict,
            "note": "Paying a statement in full does not prove your card use is healthy. What matters is whether the "
            "spending is backed by cash you actually have.",
        },
    }


def list_reserves(db: Session, card_id: uuid.UUID | None = None) -> list[dict]:
    return [
        {
            "id": str(r.id),
            "card_id": str(r.card_account_id),
            "from_account_id": str(r.from_account_id) if r.from_account_id else None,
            "amount": r.amount,
            "reserved_on": r.reserved_on.isoformat(),
            "source": r.source,
            "note": r.note,
        }
        for r in _active(db, card_id)
    ]
