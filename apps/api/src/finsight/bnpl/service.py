"""BNPL purchases (FR-BNPL-01..05).

- The purchase is recognised once, as spending at purchase (full price); the financed part becomes BNPL liability.
- An instalment paid from bank/eWallet reduces the liability (no expense). Fees are a financing cost (5950).
- An instalment charged to a credit card settles the BNPL liability and creates card liability: no second expense
  (FR-BNPL-05, AT-148). The card is later repaid from the bank as usual.
- Schedules may be weekly, fortnightly, monthly or irregular (explicit dates). Terms are read from the plan; no
  provider fee is assumed (BR-BNPL-01)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.service import get_account
from finsight.bnpl.models import BnplInstalment, BnplPlan
from finsight.commitments.models import CommitmentOccurrence
from finsight.commitments.service import _add_months, link_payment
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.instalments.service import split_evenly
from finsight.ledger import service as ledger
from finsight.ledger.models import Posting
from finsight.loans import contracts
from finsight.transactions import service as tx
from finsight.transactions.models import EventPortion

STEP = {"weekly": 7, "fortnightly": 14}


def _dates(first: date, cadence: str, n: int) -> list[date]:
    if cadence in STEP:
        return [first + timedelta(days=STEP[cadence] * i) for i in range(n)]
    return [_add_months(first, i, first.day) for i in range(n)]


def create_plan(
    db: Session,
    *,
    account_id: uuid.UUID,
    provider: str,
    purchase_date: date,
    purchase_amount: Decimal,
    count: int | None = None,
    first_due_date: date | None = None,
    cadence: str = "monthly",
    down_payment: Decimal = ZERO,
    down_payment_from_id: uuid.UUID | None = None,
    fee_total: Decimal = ZERO,
    merchant: str | None = None,
    category_code: str | None = None,
    schedule: list[dict] | None = None,
) -> BnplPlan:
    acct = get_account(db, account_id)
    if acct.kind != "bnpl":
        raise Unprocessable("not_bnpl", "Choose a BNPL account (SPayLater, Atome, TikTok PayLater, Grab PayLater...).")
    if purchase_amount <= ZERO or down_payment < ZERO or fee_total < ZERO or down_payment >= purchase_amount:
        raise Unprocessable("amount_invalid", "Check the price, down payment and fees.")
    financed = purchase_amount - down_payment
    owed_total = financed + fee_total
    if schedule:
        rows = sorted(((s["due_date"], s["amount"]) for s in schedule), key=lambda r: r[0])
        if sum((a for _, a in rows), ZERO) != owed_total:
            raise Unprocessable(
                "schedule_mismatch", f"The instalments add up to a different total than the RM{owed_total} owed."
            )
        if any(a <= ZERO for _, a in rows):
            raise Unprocessable("amount_invalid", "Each instalment must be more than RM0.00.")
        cadence = cadence if cadence in STEP or cadence == "monthly" else "irregular"
    else:
        if cadence == "irregular" or not count or count < 1 or not first_due_date:
            raise Unprocessable("schedule_required", "Enter the number of instalments and the first due date.")
        amounts = split_evenly(owed_total, count)
        rows = list(zip(_dates(first_due_date, cadence, count), amounts, strict=True))
    if down_payment > ZERO:
        if down_payment_from_id is None:
            raise Unprocessable("funding_required", "Say where the down payment was paid from.")
        src = get_account(db, down_payment_from_id)
        if src.kind not in ("bank", "cash", "ewallet", "credit_card"):
            raise Unprocessable("funding_invalid", "Pay the down payment from a bank, eWallet, cash or card.")
    cat = category_code or "5599"
    lines = [
        ledger.Line(cat, purchase_amount, "accrual"),
        ledger.Line(acct.ledger_account_id, -owed_total, "accrual"),
    ]
    if fee_total > ZERO:
        lines.append(ledger.Line("5950", fee_total, "accrual"))
    if down_payment > ZERO:
        lines.append(tx._source_line(src, down_payment))
    m = tx.get_or_create_counterparty(db, merchant, "merchant") if merchant else None
    ev, _ = tx.record_event(
        db,
        kind="bnpl_purchase",
        on=purchase_date,
        description=f"{merchant or 'Purchase'} via {provider}",
        gross=purchase_amount,
        lines=lines,
        merchant_id=m.id if m else None,
        payment_account_id=acct.id,
        portions=[EventPortion(portion="personal", category_code=cat, amount=purchase_amount)],
        payload={"category_code": cat, "provider": provider},
    )
    plan = BnplPlan(
        account_id=acct.id,
        provider=provider,
        merchant=merchant,
        purchase_date=purchase_date,
        purchase_amount=purchase_amount,
        down_payment=down_payment,
        financed_amount=financed,
        fee_total=fee_total,
        cadence=cadence,
        category_code=cat,
        purchase_event_id=ev.id,
    )
    db.add(plan)
    db.flush()
    for i, (d, a) in enumerate(rows, start=1):
        db.add(BnplInstalment(plan_id=plan.id, instalment_no=i, due_date=d, amount=a))
    db.flush()
    c = contracts.sync_commitment(
        db,
        source_kind="bnpl",
        source_id=plan.id,
        kind="bnpl_plan",
        label=f"{provider}: {merchant or 'purchase'}",
        settlement_path="via_bnpl",
        rows=[(i, d, a) for i, (d, a) in enumerate(rows, start=1)],
        cadence=cadence if cadence in STEP or cadence == "monthly" else "monthly",
        financing_account_id=acct.id,
    )
    plan.commitment_id = c.id if c else None
    db.flush()
    return plan


def get_plan(db: Session, plan_id: uuid.UUID) -> BnplPlan:
    p = db.get(BnplPlan, plan_id)
    if p is None:
        raise NotFound("bnpl_not_found", "That BNPL purchase doesn't exist.")
    return p


def pay_instalment(
    db: Session, instalment_id: uuid.UUID, *, on: date, from_account_id: uuid.UUID, amount: Decimal | None = None
) -> BnplInstalment:
    inst = db.get(BnplInstalment, instalment_id)
    if inst is None:
        raise NotFound("instalment_not_found", "That instalment doesn't exist.")
    if inst.status != "due":
        raise Conflict("already_paid", "This instalment is already paid.")
    plan = get_plan(db, inst.plan_id)
    acct = get_account(db, plan.account_id)
    src = get_account(db, from_account_id)
    amt = inst.amount if amount is None else amount
    if amt != inst.amount:
        raise Unprocessable("amount_invalid", f"This instalment is RM{inst.amount}. Record a late fee separately.")
    if src.kind not in ("bank", "cash", "ewallet", "credit_card"):
        raise Unprocessable("funding_invalid", "Pay from a bank, eWallet, cash or credit card.")
    via_card = src.kind == "credit_card"
    lines = [
        ledger.Line(acct.ledger_account_id, amt, "cash_movement"),
        ledger.Line(src.ledger_account_id, -amt, "cash_movement"),
    ]
    ev, j = tx.record_event(
        db,
        kind="bnpl_card_settlement" if via_card else "bnpl_payment",
        on=on,
        description=f"{plan.provider} instalment {inst.instalment_no}"
        + (f" charged to {src.nickname}" if via_card else ""),
        gross=amt,
        lines=lines,
        payment_account_id=src.id,
        payload={"bnpl_plan_id": str(plan.id), "instalment_no": inst.instalment_no},
    )
    inst.status, inst.paid_on, inst.paid_via, inst.paid_event_id = (
        "card_settled" if via_card else "paid",
        on,
        "card" if via_card else "cash",
        ev.id,
    )
    if all(i.status != "due" for i in instalments(db, plan.id)):
        plan.status = "completed"
    occ = db.scalar(
        select(CommitmentOccurrence).where(
            CommitmentOccurrence.commitment_id == plan.commitment_id, CommitmentOccurrence.due_date == inst.due_date
        )
    )
    if occ is not None:
        p = db.scalar(select(Posting).where(Posting.journal_id == j.id, Posting.amount > 0))
        link_payment(db, occ.id, posting_id=p.id, amount=amt)
    db.flush()
    return inst


def late_fee(db: Session, plan_id: uuid.UUID, *, on: date, amount: Decimal):
    """A late fee is added to what is owed and is a financing cost (never spending)."""
    plan = get_plan(db, plan_id)
    return tx.charge(
        db,
        on=on,
        amount=amount,
        account_id=plan.account_id,
        account_code="5950",
        description=f"{plan.provider} late fee",
    )


def instalments(db: Session, plan_id: uuid.UUID) -> list[BnplInstalment]:
    return list(
        db.scalars(
            select(BnplInstalment).where(BnplInstalment.plan_id == plan_id).order_by(BnplInstalment.instalment_no)
        )
    )


def plan_view(db: Session, plan: BnplPlan, today: date) -> dict:
    rows = instalments(db, plan.id)
    due = [r for r in rows if r.status == "due"]
    paid = [r for r in rows if r.status != "due"]
    return {
        "id": str(plan.id),
        "account_id": str(plan.account_id),
        "provider": plan.provider,
        "merchant": plan.merchant,
        "purchase_date": plan.purchase_date.isoformat(),
        "purchase_amount": plan.purchase_amount,
        "down_payment": plan.down_payment,
        "financed": plan.financed_amount,
        "fees": plan.fee_total,
        "count": len(rows),
        "cadence": plan.cadence,
        "status": plan.status,
        "paid": sum((r.amount for r in paid), ZERO),
        "remaining": sum((r.amount for r in due), ZERO),
        "paid_via_card": sum((r.amount for r in rows if r.status == "card_settled"), ZERO),
        "overdue": sum((r.amount for r in due if r.due_date < today), ZERO),
        "next_due": due[0].due_date.isoformat() if due else None,
        "instalments": [
            {
                "id": str(r.id),
                "no": r.instalment_no,
                "due_date": r.due_date.isoformat(),
                "amount": r.amount,
                "status": r.status,
                "paid_on": r.paid_on.isoformat() if r.paid_on else None,
                "paid_via": r.paid_via,
                "overdue": r.status == "due" and r.due_date < today,
            }
            for r in rows
        ],
    }


def overview(db: Session, today: date) -> dict:
    plans = list(db.scalars(select(BnplPlan).order_by(BnplPlan.purchase_date.desc())))
    views = [plan_view(db, p, today) for p in plans]
    outstanding = ZERO
    for fa in {p.account_id for p in plans}:
        outstanding += -ledger.balance(db, get_account(db, fa).ledger_account_id, today)
    return {
        "outstanding": outstanding,
        "remaining_scheduled": sum((v["remaining"] for v in views), ZERO),
        "overdue": sum((v["overdue"] for v in views), ZERO),
        "plans": views,
    }
