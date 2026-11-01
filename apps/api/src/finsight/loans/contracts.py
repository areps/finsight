"""Contract schedules → commitment occurrences (FR-COM-19, FR-COM-18 Phase 4 part).

A loan, BNPL purchase or card instalment plan owns a contractual schedule. This bridge mirrors that schedule into a
`commitment` with `amount_kind='schedule'` and one occurrence per instalment (amount basis 'contract'). Commitments
are planning records: nothing here writes a journal (INV-10). The commitment engine never regenerates these
occurrences (see `commitments.service._regenerate`)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.commitments.models import Commitment, CommitmentOccurrence, CommitmentPaymentLink, CommitmentVersion
from finsight.core.errors import Unprocessable
from finsight.loans.models import ContractCommitment

Row = tuple[int, date, Decimal]  # (instalment no., due date, contractual amount)


def commitment_for(db: Session, source_kind: str, source_id: uuid.UUID) -> Commitment | None:
    cc = db.scalar(
        select(ContractCommitment).where(
            ContractCommitment.source_kind == source_kind, ContractCommitment.source_id == source_id
        )
    )
    return db.get(Commitment, cc.commitment_id) if cc else None


def sync_commitment(
    db: Session,
    *,
    source_kind: str,
    source_id: uuid.UUID,
    kind: str,
    label: str,
    settlement_path: str,
    rows: list[Row],
    cadence: str = "monthly",
    funding_account_id: uuid.UUID | None = None,
    financing_account_id: uuid.UUID | None = None,
) -> Commitment | None:
    """Create or refresh the commitment that carries a contract's schedule. Occurrences that already have a payment
    linked are never touched; future unlinked ones are rebuilt from the schedule."""
    if not rows:
        return None
    rows = sorted(rows, key=lambda r: r[0])
    if len({r[1] for r in rows}) != len(rows):
        raise Unprocessable("schedule_dates_clash", "Two instalments fall on the same date.")
    c = commitment_for(db, source_kind, source_id)
    first, last = rows[0][1], rows[-1][1]
    if c is None:
        c = Commitment(
            kind=kind,
            label=label,
            settlement_path=settlement_path,
            funding_account_id=funding_account_id,
            financing_account_id=financing_account_id,
            start_date=first,
            end_date=last,
            amount_kind="schedule",
            total_payments=len(rows),
        )
        db.add(c)
        db.flush()
        db.add(
            CommitmentVersion(
                commitment_id=c.id, effective_from=first, cadence=cadence, expected_amount=rows[0][2], reason="created"
            )
        )
        db.add(ContractCommitment(commitment_id=c.id, source_kind=source_kind, source_id=source_id))
    else:
        c.label, c.end_date, c.total_payments = label, last, len(rows)
        c.status = "active"
    db.flush()
    linked = {o for (o,) in db.execute(select(CommitmentPaymentLink.occurrence_id))}
    existing = {
        o.due_date: o
        for o in db.scalars(select(CommitmentOccurrence).where(CommitmentOccurrence.commitment_id == c.id))
    }
    wanted = {r[1] for r in rows}
    for d, o in list(existing.items()):
        if d not in wanted and o.id not in linked and o.status in ("expected", "matched", "overdue"):
            db.delete(o)
            del existing[d]
    db.flush()
    for no, due, amount in rows:
        o = existing.get(due)
        if o is None:
            db.add(
                CommitmentOccurrence(
                    commitment_id=c.id,
                    due_date=due,
                    sequence_no=no,
                    sequence_total=len(rows),
                    expected_amount=amount,
                    amount_basis="contract",
                )
            )
        elif o.id not in linked:
            o.sequence_no, o.sequence_total, o.expected_amount, o.amount_basis = no, len(rows), amount, "contract"
    db.flush()
    return c


def cancel_commitment(db: Session, source_kind: str, source_id: uuid.UUID, status: str = "completed") -> None:
    c = commitment_for(db, source_kind, source_id)
    if c is not None:
        c.status = status
        db.flush()
