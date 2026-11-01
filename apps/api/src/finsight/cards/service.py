"""Credit card statement cycles, payment allocation and planned payments (CR-001, accounting-model §5).

Figures are kept separate: ledger outstanding (Finsight) · bank-reported figures · statement figures ·
derived remaining due · planned payments (not ledger).
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from finsight.accounts.models import CreditCardProfile, FinancialAccount
from finsight.accounts.service import get_account, latest_reported
from finsight.cards.models import (
    COMPONENTS,
    CardCycle,
    CardCycleComponent,
    CardCycleRevision,
    CardPaymentAllocation,
    PlannedPayment,
)
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, Posting


def _card(db: Session, card_id: uuid.UUID) -> FinancialAccount:
    c = get_account(db, card_id)
    if c.kind != "credit_card":
        raise Unprocessable("not_card", "Choose a credit card.")
    return c


def _payments(db: Session, card: FinancialAccount) -> list[tuple[Posting, date]]:
    """Card-side lines of repayment journals that have not been reversed."""
    rows = db.execute(
        select(Posting, Journal)
        .join(Journal)
        .where(
            Posting.ledger_account_id == card.ledger_account_id, Posting.amount > 0, Journal.kind == "card_repayment"
        )
    )
    reversed_ids = {
        j for (j,) in db.execute(select(Journal.reverses_journal_id).where(Journal.reverses_journal_id.is_not(None)))
    }
    return sorted(((p, j.effective_date) for p, j in rows if j.id not in reversed_ids), key=lambda x: (x[1], x[0].id))


def reallocate(db: Session, card: FinancialAccount) -> None:
    """Oldest open cycle first; a payment pays statements issued on or before its date. User overrides kept."""
    cycles = list(
        db.scalars(select(CardCycle).where(CardCycle.card_account_id == card.id).order_by(CardCycle.statement_date))
    )
    cycle_ids = [c.id for c in cycles]
    reversed_journals = select(Journal.reverses_journal_id).where(Journal.reverses_journal_id.is_not(None))
    dead = select(Posting.id).where(Posting.journal_id.in_(reversed_journals))
    if cycle_ids:  # allocations of reversed payments no longer count, whoever made them
        db.execute(
            delete(CardPaymentAllocation).where(
                CardPaymentAllocation.card_cycle_id.in_(cycle_ids), CardPaymentAllocation.posting_id.in_(dead)
            )
        )
    if cycle_ids:
        db.execute(
            delete(CardPaymentAllocation).where(
                CardPaymentAllocation.card_cycle_id.in_(cycle_ids), CardPaymentAllocation.method == "auto_oldest_open"
            )
        )
    db.flush()
    allocated: dict[uuid.UUID, Decimal] = {c.id: ZERO for c in cycles}
    user_by_posting: dict[uuid.UUID, Decimal] = {}
    for a in db.scalars(
        select(CardPaymentAllocation).where(CardPaymentAllocation.card_cycle_id.in_(cycle_ids or [None]))
    ):
        allocated[a.card_cycle_id] += a.amount
        user_by_posting[a.posting_id] = user_by_posting.get(a.posting_id, ZERO) + a.amount
    for p, paid_on in _payments(db, card):
        left = p.amount - user_by_posting.get(p.id, ZERO)
        for c in cycles:
            if left <= ZERO:
                break
            if c.statement_date > paid_on:
                continue
            room = c.statement_balance - allocated[c.id]
            if room <= ZERO:
                continue
            take = min(room, left)
            db.add(CardPaymentAllocation(card_cycle_id=c.id, posting_id=p.id, amount=take, method="auto_oldest_open"))
            allocated[c.id] += take
            left -= take
    db.flush()


def allocate_payment(db: Session, card: FinancialAccount, posting: Posting, overrides: list[dict] | None) -> None:
    if overrides:
        total = sum((o["amount"] for o in overrides), ZERO)
        if total > posting.amount:
            raise Unprocessable("allocation_invalid", "You can't allocate more than you paid.")
        for o in overrides:
            cyc = db.get(CardCycle, o["card_cycle_id"])
            if cyc is None or cyc.card_account_id != card.id:
                raise Unprocessable("cycle_invalid", "That statement belongs to another card.")
            db.add(
                CardPaymentAllocation(card_cycle_id=cyc.id, posting_id=posting.id, amount=o["amount"], method="user")
            )
        db.flush()
    reallocate(db, card)


def create_cycle(
    db: Session,
    card_id: uuid.UUID,
    *,
    statement_date: date,
    due_date: date,
    statement_balance: Decimal,
    minimum_due: Decimal,
    previous_balance: Decimal | None = None,
) -> CardCycle:
    card = _card(db, card_id)
    if db.scalar(
        select(CardCycle.id).where(CardCycle.card_account_id == card.id, CardCycle.statement_date == statement_date)
    ):
        raise Conflict("cycle_duplicate", "There's already a statement for that date.")
    if due_date <= statement_date:
        raise Unprocessable("due_date_invalid", "The due date must be after the statement date.")
    if minimum_due < ZERO or (statement_balance > ZERO and minimum_due > statement_balance):
        raise Unprocessable("minimum_invalid", "Minimum due can't be more than the statement balance.")
    c = CardCycle(
        card_account_id=card.id,
        statement_date=statement_date,
        due_date=due_date,
        statement_balance=statement_balance,
        minimum_due=minimum_due,
        previous_balance=previous_balance,
    )
    db.add(c)
    db.flush()
    reallocate(db, card)
    _phase4_hooks(db, c)
    return c


def _phase4_hooks(db: Session, c: CardCycle) -> None:
    """A statement arrived: record the variance to any kept estimate (FR-CC-13) and assign each active plan's next
    instalment to this cycle once (FR-CC-14). Neither posts anything."""
    from finsight.cards.minimum import on_statement
    from finsight.instalments.service import bill_due

    on_statement(db, c)
    bill_due(db, c.card_account_id, c)


def update_cycle(db: Session, cycle_id: uuid.UUID, changes: dict, reason: str | None) -> CardCycle:
    c = db.get(CardCycle, cycle_id)
    if c is None:
        raise NotFound("cycle_not_found", "That statement doesn't exist.")
    snapshot = {
        k: str(getattr(c, k))
        for k in ("statement_date", "due_date", "statement_balance", "minimum_due", "previous_balance", "verified")
    }
    if c.verified:
        if not reason:
            raise Unprocessable("reason_required", "This statement is verified. Say why you're changing it.")
        db.add(CardCycleRevision(card_cycle_id=c.id, previous=snapshot, reason=reason))
    for k in ("statement_date", "due_date", "statement_balance", "minimum_due", "previous_balance", "verified"):
        if k in changes and changes[k] is not None:
            setattr(c, k, changes[k])
    db.flush()
    reallocate(db, db.get(FinancialAccount, c.card_account_id))
    return c


LINE_TYPE_COMPONENT = {
    "purchase": "purchases",
    "cash_advance": "cash_advances",
    "fee": "fees",
    "fx_fee": "fees",
    "interest_charge": "finance_charges",
    "instalment": "instalments_billed",
    "balance_transfer": "balance_transfers_in",
    "payment": "payments",
    "refund": "refunds",
    "reversal": "reversals",
    "cashback": "rebates",
}


def record_statement(
    db: Session,
    card_id: uuid.UUID,
    *,
    statement_date: date,
    due_date: date,
    statement_balance: Decimal,
    minimum_due: Decimal,
    previous_balance: Decimal | None,
    components: dict[str, Decimal],
    document_id: uuid.UUID | None,
) -> CardCycle:
    """An imported, reconciled card statement becomes the cycle's figures (AT-136): the statement minimum and
    balance are actuals; a manual cycle for the same date is replaced with its old figures kept as a revision
    (the variance stays visible). Statement figures are also kept as reported figures, never posted."""
    from finsight.accounts.service import add_reported_figure

    card = _card(db, card_id)
    c = db.scalar(
        select(CardCycle).where(CardCycle.card_account_id == card.id, CardCycle.statement_date == statement_date)
    )
    if c is None:
        c = create_cycle(
            db,
            card.id,
            statement_date=statement_date,
            due_date=due_date,
            statement_balance=statement_balance,
            minimum_due=minimum_due,
            previous_balance=previous_balance,
        )
    else:
        snapshot = {
            k: str(getattr(c, k))
            for k in (
                "statement_date",
                "due_date",
                "statement_balance",
                "minimum_due",
                "previous_balance",
                "verified",
                "source",
            )
        }
        db.add(CardCycleRevision(card_cycle_id=c.id, previous=snapshot, reason="Replaced by imported statement"))
        c.due_date, c.statement_balance, c.minimum_due = due_date, statement_balance, minimum_due
        c.previous_balance = previous_balance
    c.source, c.verified = "statement", True
    db.flush()
    set_components(db, c.id, components)
    add_reported_figure(
        db,
        kind="statement_balance",
        amount=statement_balance,
        as_of=statement_date,
        account_id=card.id,
        note="From imported statement",
        source="statement",
        document_id=document_id,
    )
    reallocate(db, card)
    _phase4_hooks(db, c)
    return c


def set_components(db: Session, cycle_id: uuid.UUID, components: dict[str, Decimal]) -> None:
    for k in components:
        if k not in COMPONENTS:
            raise Unprocessable("component_invalid", f"Unknown statement item {k}.")
    db.execute(delete(CardCycleComponent).where(CardCycleComponent.card_cycle_id == cycle_id))
    for k, v in components.items():
        db.add(CardCycleComponent(card_cycle_id=cycle_id, component=k, amount=v))
    db.flush()


def cycle_status(db: Session, c: CardCycle, today: date) -> dict:
    card = db.get(FinancialAccount, c.card_account_id)
    profile = db.get(CreditCardProfile, card.id)
    allocated = sum(
        (
            a.amount
            for a in db.scalars(select(CardPaymentAllocation).where(CardPaymentAllocation.card_cycle_id == c.id))
        ),
        ZERO,
    )
    credits = ZERO
    rows = db.execute(
        select(Posting, Journal)
        .join(Journal)
        .where(
            Posting.ledger_account_id == card.ledger_account_id,
            Posting.amount > 0,
            Journal.kind != "card_repayment",
            Journal.effective_date > c.statement_date,
            Journal.effective_date <= today,
        )
    )
    for p, j in rows:
        if j.reverses_journal_id or ledger.is_reversed(db, j.id):  # CR-F12: undone credits never reduce what's due
            continue
        credits += p.amount
    from finsight.settings.service import get_setting

    counts_credits = bool(profile and profile.remaining_due_counts_credits) or bool(
        get_setting(db, "card_remaining_due_counts_credits")
    )
    reduce_by = allocated + (credits if counts_credits else ZERO)
    planned = list(
        db.scalars(
            select(PlannedPayment).where(PlannedPayment.card_cycle_id == c.id, PlannedPayment.status == "planned")
        )
    )
    planned_total = sum((p.amount for p in planned), ZERO)
    remaining_min = max(ZERO, c.minimum_due - reduce_by)
    return {
        "id": str(c.id),
        "statement_date": c.statement_date.isoformat(),
        "due_date": c.due_date.isoformat(),
        "previous_balance": c.previous_balance,
        "statement_balance": c.statement_balance,
        "minimum_due": c.minimum_due,
        "source": c.source,
        "verified": c.verified,
        "payments_allocated": allocated,
        "credits_since_statement": credits,
        "remaining_due": max(ZERO, c.statement_balance - reduce_by),
        "remaining_minimum_due": remaining_min,
        "planned_total": planned_total,
        "planned_shortfall_vs_minimum": max(ZERO, remaining_min - planned_total),
        "days_to_due": (c.due_date - today).days,
        "planned_payments": [
            {
                "id": str(p.id),
                "amount": p.amount,
                "planned_date": p.planned_date.isoformat(),
                "from_account_id": str(p.from_account_id) if p.from_account_id else None,
            }
            for p in planned
        ],
        "components": {
            x.component: x.amount
            for x in db.scalars(select(CardCycleComponent).where(CardCycleComponent.card_cycle_id == c.id))
        },
    }


def card_view(db: Session, card: FinancialAccount, today: date) -> dict:
    profile = db.get(CreditCardProfile, card.id)
    outstanding = -ledger.balance(db, card.ledger_account_id, today)
    cycles = list(
        db.scalars(
            select(CardCycle).where(CardCycle.card_account_id == card.id).order_by(CardCycle.statement_date.desc())
        )
    )
    total_paid = sum((p.amount for p, _ in _payments(db, card)), ZERO)
    total_alloc = sum(
        (
            a.amount
            for a in db.scalars(
                select(CardPaymentAllocation).where(
                    CardPaymentAllocation.card_cycle_id.in_([c.id for c in cycles] or [None])
                )
            )
        ),
        ZERO,
    )
    rf = latest_reported(db, card.id, "current_outstanding")
    limit = profile.credit_limit if profile else None
    return {
        "id": str(card.id),
        "nickname": card.nickname,
        "masked_number": card.masked_number,
        "credit_limit": limit,
        "statement_day": profile.statement_day if profile else None,
        "due_day": profile.due_day if profile else None,
        "ledger_current_outstanding": outstanding,
        "utilisation_pct": (outstanding / limit * 100).quantize(Decimal("0.1")) if limit else None,
        "bank_reported_outstanding": {
            "amount": rf.amount,
            "as_of": rf.as_of.isoformat(),
            "difference_vs_ledger": rf.amount - (-ledger.balance(db, card.ledger_account_id, rf.as_of)),
        }
        if rf
        else None,
        "unallocated_credit": total_paid - total_alloc,
        "latest_cycle": cycle_status(db, cycles[0], today) if cycles else None,
        "cycles": [cycle_status(db, c, today) for c in cycles],
    }


def add_planned(
    db: Session, cycle_id: uuid.UUID, *, amount: Decimal, planned_date: date, from_account_id: uuid.UUID | None
) -> PlannedPayment:
    if db.get(CardCycle, cycle_id) is None:
        raise NotFound("cycle_not_found", "That statement doesn't exist.")
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount must be more than RM0.00.")
    p = PlannedPayment(
        card_cycle_id=cycle_id, amount=amount, planned_date=planned_date, from_account_id=from_account_id
    )
    db.add(p)
    db.flush()
    return p


def cancel_planned(db: Session, planned_id: uuid.UUID) -> None:
    p = db.get(PlannedPayment, planned_id)
    if p is None:
        raise NotFound("planned_not_found", "That planned payment doesn't exist.")
    p.status = "cancelled"
