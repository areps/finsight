"""Manual commitments (CR-005). Planning records only — this module never writes the ledger (INV-10)."""

import calendar
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from finsight.accounts.service import get_account, get_or_create_counterparty
from finsight.commitments.models import (
    CADENCES,
    KINDS,
    PATHS,
    Commitment,
    CommitmentOccurrence,
    CommitmentPaymentLink,
    CommitmentVersion,
)
from finsight.core.errors import NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.ledger.models import Posting

HORIZON_MONTHS = 12
MONTHLY_FACTOR = {
    "weekly": Decimal("52") / 12,
    "fortnightly": Decimal("26") / 12,
    "monthly": Decimal(1),
    "quarterly": Decimal(1) / 3,
    "annual": Decimal(1) / 12,
}
GROUP = {
    "subscription": "subscriptions",
    "recurring_bill": "bills",
    "insurance": "bills",
    "bank_financing": "loans_instalments",
    "non_bank_financing": "loans_instalments",
    "bnpl_plan": "loans_instalments",
    "card_instalment": "loans_instalments",
    "payroll_deduction": "loans_instalments",
    "other_scheduled": "other",
}


def _add_months(d: date, n: int, day: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def _dates(start: date, cadence: str, due_day: int | None, until: date, count: int | None) -> list[date]:
    out: list[date] = []
    if cadence in ("weekly", "fortnightly"):
        step = timedelta(days=7 if cadence == "weekly" else 14)
        d = start
        while d <= until and (count is None or len(out) < count):
            out.append(d)
            d += step
        return out
    months = {"monthly": 1, "quarterly": 3, "annual": 12}[cadence]
    day = due_day or start.day
    k = 0
    d = _add_months(start, 0, day)
    if d < start:
        k, d = 1, _add_months(start, months, day)
    while d <= until and (count is None or len(out) < count):
        out.append(d)
        k += 1
        d = _add_months(start, k * months, day)
    return out


def _current_version(db: Session, c: Commitment, on: date | None = None) -> CommitmentVersion:
    q = select(CommitmentVersion).where(CommitmentVersion.commitment_id == c.id)
    if on:
        q = q.where(CommitmentVersion.effective_from <= on)
    v = db.scalar(q.order_by(CommitmentVersion.effective_from.desc()).limit(1))
    return v or db.scalar(
        select(CommitmentVersion)
        .where(CommitmentVersion.commitment_id == c.id)
        .order_by(CommitmentVersion.effective_from)
        .limit(1)
    )


def _regenerate(db: Session, c: Commitment, from_date: date) -> None:
    """Rebuild future expected occurrences that have no payments linked."""
    from finsight.loans.models import ContractCommitment

    if db.get(ContractCommitment, c.id) is not None:  # FR-COM-19: a contract's own schedule owns its occurrences
        return
    linked = {o for (o,) in db.execute(select(CommitmentPaymentLink.occurrence_id))}
    for o in db.scalars(
        select(CommitmentOccurrence).where(
            CommitmentOccurrence.commitment_id == c.id, CommitmentOccurrence.due_date >= from_date
        )
    ):
        if o.id not in linked:
            db.delete(o)
    db.flush()
    if c.status != "active":
        return
    v = _current_version(db, c, from_date)
    horizon = _add_months(max(from_date, c.start_date), HORIZON_MONTHS, 28)
    until = min(c.end_date, horizon) if c.end_date else horizon
    existing = {
        o.due_date for o in db.scalars(select(CommitmentOccurrence).where(CommitmentOccurrence.commitment_id == c.id))
    }
    all_dates = _dates(c.start_date, v.cadence, v.due_day, until, c.total_payments)
    for i, d in enumerate(all_dates, start=1):
        if d < from_date or d in existing:
            continue
        vv = _current_version(db, c, d)
        db.add(
            CommitmentOccurrence(
                commitment_id=c.id,
                due_date=d,
                expected_amount=vv.expected_amount,
                amount_basis="fixed" if c.amount_kind == "fixed" else "estimate",
                sequence_no=i if c.total_payments else None,
                sequence_total=c.total_payments,
            )
        )
    db.flush()


def create(
    db: Session,
    *,
    kind: str,
    label: str,
    settlement_path: str,
    cadence: str,
    start_date: date,
    provider: str | None = None,
    funding_account_id: uuid.UUID | None = None,
    financing_account_id: uuid.UUID | None = None,
    due_day: int | None = None,
    amount_kind: str = "fixed",
    expected_amount: Decimal | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    end_date: date | None = None,
    total_payments: int | None = None,
    category_code: str | None = None,
    original_principal: Decimal | None = None,
) -> Commitment:
    if kind not in KINDS or settlement_path not in PATHS or cadence not in CADENCES:
        raise Unprocessable("commitment_invalid", "Check the commitment type, how it's paid and how often.")
    if amount_kind == "fixed" and (expected_amount is None or expected_amount <= ZERO):
        raise Unprocessable("amount_invalid", "Enter the usual amount.")
    if amount_kind == "variable" and (amount_min is None or amount_max is None or amount_min > amount_max):
        raise Unprocessable("amount_invalid", "Enter the usual lowest and highest amounts.")
    if funding_account_id:
        fa = get_account(db, funding_account_id)
        expected_path = {"credit_card": "via_card", "ewallet": "via_ewallet", "bnpl": "via_bnpl"}.get(
            fa.kind, "direct_cash"
        )
        if settlement_path != "payroll_deduction" and settlement_path != expected_path:
            raise Unprocessable("settlement_path_mismatch", f"{fa.nickname} implies '{expected_path}'.")
    prov = get_or_create_counterparty(db, provider, "merchant") if provider else None
    c = Commitment(
        kind=kind,
        label=label,
        provider_counterparty_id=prov.id if prov else None,
        funding_account_id=funding_account_id,
        settlement_path=settlement_path,
        financing_account_id=financing_account_id,
        start_date=start_date,
        end_date=end_date,
        amount_kind=amount_kind,
        total_payments=total_payments,
        category_code=category_code,
        original_principal=original_principal,
    )
    db.add(c)
    db.flush()
    exp = (
        expected_amount
        if expected_amount is not None
        else (((amount_min + amount_max) / 2).quantize(Decimal("0.01")) if amount_min is not None else None)
    )
    db.add(
        CommitmentVersion(
            commitment_id=c.id,
            effective_from=start_date,
            cadence=cadence,
            due_day=due_day,
            expected_amount=exp,
            amount_min=amount_min,
            amount_max=amount_max,
        )
    )
    db.flush()
    _regenerate(db, c, start_date)
    return c


def get(db: Session, cid: uuid.UUID) -> Commitment:
    c = db.get(Commitment, cid)
    if c is None:
        raise NotFound("commitment_not_found", "That commitment doesn't exist.")
    return c


def update(db: Session, cid: uuid.UUID, *, effective_from: date, changes: dict) -> Commitment:
    c = get(db, cid)
    for k in ("label", "end_date", "status", "funding_account_id", "category_code"):
        if k in changes and changes[k] is not None:
            setattr(c, k, changes[k])
    if c.status not in ("active", "paused", "completed", "cancelled"):
        raise Unprocessable("status_invalid", "Unknown status.")
    vkeys = ("cadence", "due_day", "expected_amount", "amount_min", "amount_max")
    if any(changes.get(k) is not None for k in vkeys):
        cur = _current_version(db, c, effective_from)
        v = db.scalar(
            select(CommitmentVersion).where(
                CommitmentVersion.commitment_id == c.id, CommitmentVersion.effective_from == effective_from
            )
        )
        if v is None:
            v = CommitmentVersion(
                commitment_id=c.id,
                effective_from=effective_from,
                cadence=cur.cadence,
                due_day=cur.due_day,
                expected_amount=cur.expected_amount,
                amount_min=cur.amount_min,
                amount_max=cur.amount_max,
                reason="user_edit",
            )
            db.add(v)
        for k in vkeys:
            if changes.get(k) is not None:
                setattr(v, k, changes[k])
        db.flush()
    _regenerate(db, c, effective_from)
    return c


def _occ_paid(db: Session, o: CommitmentOccurrence) -> Decimal:
    return Decimal(
        db.scalar(
            select(func.coalesce(func.sum(CommitmentPaymentLink.amount), 0))
            .join(Posting, Posting.id == CommitmentPaymentLink.posting_id)
            .where(
                CommitmentPaymentLink.occurrence_id == o.id,
                CommitmentPaymentLink.link_kind.in_(("charge", "payment", "early_settlement")),
                Posting.journal_id.not_in(ledger.reversed_journals()),  # a reversed payment no longer pays it
            )
        )
        or 0
    )


def _refresh_status(db: Session, o: CommitmentOccurrence) -> None:
    paid = _occ_paid(db, o)
    if paid == ZERO:
        o.status = "expected"
    elif o.expected_amount is None or paid >= o.expected_amount:
        o.status = "paid"
    else:
        o.status = "partially_paid"
    db.flush()


def refresh_for_journals(db: Session, journal_ids: list[uuid.UUID]) -> None:
    """A reversed payment no longer pays its occurrence: recompute the status of every occurrence it was linked to."""
    occ_ids = db.scalars(
        select(CommitmentPaymentLink.occurrence_id)
        .join(Posting, Posting.id == CommitmentPaymentLink.posting_id)
        .where(Posting.journal_id.in_(journal_ids))
    )
    for oid in set(occ_ids):
        _refresh_status(db, db.get(CommitmentOccurrence, oid))


def link_payment(
    db: Session, occurrence_id: uuid.UUID, *, posting_id: uuid.UUID, amount: Decimal, link_kind: str = "payment"
) -> CommitmentPaymentLink:
    o = db.get(CommitmentOccurrence, occurrence_id)
    if o is None:
        raise NotFound("occurrence_not_found", "That expected payment doesn't exist.")
    p = db.get(Posting, posting_id)
    if p is None:
        raise NotFound("posting_not_found", "That transaction line doesn't exist.")
    used = Decimal(
        db.scalar(
            select(func.coalesce(func.sum(CommitmentPaymentLink.amount), 0)).where(
                CommitmentPaymentLink.posting_id == p.id
            )
        )
        or 0
    )
    if amount <= ZERO or used + amount > abs(p.amount):
        raise Unprocessable("link_amount_invalid", "That's more than the transaction amount.")
    lk = db.scalar(
        select(CommitmentPaymentLink).where(
            CommitmentPaymentLink.occurrence_id == o.id, CommitmentPaymentLink.posting_id == p.id
        )
    )
    if lk is not None:
        lk.amount += amount
    else:
        lk = CommitmentPaymentLink(occurrence_id=o.id, posting_id=p.id, amount=amount, link_kind=link_kind)
        db.add(lk)
    db.flush()
    _refresh_status(db, o)
    return lk


def unlink(db: Session, link_id: uuid.UUID) -> None:
    lk = db.get(CommitmentPaymentLink, link_id)
    if lk is None:
        raise NotFound("link_not_found", "That link doesn't exist.")
    o = db.get(CommitmentOccurrence, lk.occurrence_id)
    db.execute(delete(CommitmentPaymentLink).where(CommitmentPaymentLink.id == link_id))
    db.flush()
    _refresh_status(db, o)


def view(db: Session, c: Commitment, today: date) -> dict:
    v = _current_version(db, c, today)
    nxt = db.scalar(
        select(CommitmentOccurrence)
        .where(
            CommitmentOccurrence.commitment_id == c.id,
            CommitmentOccurrence.due_date >= today,
            CommitmentOccurrence.status.in_(("expected", "partially_paid")),
        )
        .order_by(CommitmentOccurrence.due_date)
        .limit(1)
    )
    paid_count = (
        db.scalar(
            select(func.count())
            .select_from(CommitmentOccurrence)
            .where(CommitmentOccurrence.commitment_id == c.id, CommitmentOccurrence.status == "paid")
        )
        or 0
    )
    monthly = (v.expected_amount * MONTHLY_FACTOR[v.cadence]).quantize(Decimal("0.01")) if v.expected_amount else None
    return {
        "id": str(c.id),
        "kind": c.kind,
        "group": GROUP[c.kind],
        "label": c.label,
        "status": c.status,
        "settlement_path": c.settlement_path,
        "funding_account_id": str(c.funding_account_id) if c.funding_account_id else None,
        "cadence": v.cadence,
        "due_day": v.due_day,
        "amount_kind": c.amount_kind,
        "expected_amount": v.expected_amount,
        "amount_min": v.amount_min,
        "amount_max": v.amount_max,
        "monthly_equivalent": monthly,
        "start_date": c.start_date.isoformat(),
        "end_date": c.end_date.isoformat() if c.end_date else None,
        "total_payments": c.total_payments,
        "payments_made": paid_count,
        "remaining_payments": (c.total_payments - paid_count) if c.total_payments else None,
        "next_due": {"date": nxt.due_date.isoformat(), "amount": nxt.expected_amount, "status": nxt.status}
        if nxt
        else None,
    }


def occurrences(db: Session, cid: uuid.UUID) -> list[dict]:
    out = []
    for o in db.scalars(
        select(CommitmentOccurrence)
        .where(CommitmentOccurrence.commitment_id == cid)
        .order_by(CommitmentOccurrence.due_date)
    ):
        links = list(db.scalars(select(CommitmentPaymentLink).where(CommitmentPaymentLink.occurrence_id == o.id)))
        paid = _occ_paid(db, o)
        out.append(
            {
                "id": str(o.id),
                "due_date": o.due_date.isoformat(),
                "expected_amount": o.expected_amount,
                "sequence_no": o.sequence_no,
                "sequence_total": o.sequence_total,
                "status": o.status,
                "paid": paid,
                "outstanding": max(ZERO, (o.expected_amount or ZERO) - paid) if o.expected_amount else None,
                "links": [
                    {"id": str(x.id), "posting_id": str(x.posting_id), "amount": x.amount, "link_kind": x.link_kind}
                    for x in links
                ],
            }
        )
    return out


def upcoming(db: Session, today: date, days: int = 30) -> list[dict]:
    q = (
        select(CommitmentOccurrence, Commitment)
        .join(Commitment)
        .where(
            Commitment.status == "active",
            CommitmentOccurrence.due_date >= today,
            CommitmentOccurrence.due_date <= today + timedelta(days=days),
            CommitmentOccurrence.status.in_(("expected", "partially_paid")),
        )
        .order_by(CommitmentOccurrence.due_date)
    )
    how = {
        "via_card": "charged to card — paid when you pay the card bill",
        "direct_cash": "paid from bank",
        "via_ewallet": "paid from eWallet",
        "via_bnpl": "via BNPL",
        "payroll_deduction": "deducted from salary",
    }
    return [
        {
            "commitment_id": str(c.id),
            "label": c.label,
            "kind": c.kind,
            "due_date": o.due_date.isoformat(),
            "expected_amount": o.expected_amount,
            "status": o.status,
            "how_paid": how[c.settlement_path],
            "settlement_path": c.settlement_path,
        }
        for o, c in db.execute(q)
    ]


def summary(db: Session, today: date) -> dict:
    totals = {"subscriptions": ZERO, "bills": ZERO, "loans_instalments": ZERO, "other": ZERO}
    items = []
    for c in db.scalars(select(Commitment).where(Commitment.status == "active")):
        v = view(db, c, today)
        items.append(v)
        if v["monthly_equivalent"] and c.kind != "card_instalment":  # inside the card payable (FR-CC-14)
            totals[v["group"]] += v["monthly_equivalent"]
    ending_soon = [
        i for i in items if i["end_date"] and date.fromisoformat(i["end_date"]) <= today + timedelta(days=60)
    ]
    return {
        "monthly_totals": totals,
        "total_monthly": sum(totals.values(), ZERO),
        "items": items,
        "ending_soon": ending_soon,
    }
