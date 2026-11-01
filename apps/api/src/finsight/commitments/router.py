"""HTTP routes: Manual commitments and payment links."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field
from sqlalchemy import select

from finsight.commitments import service as commitments
from finsight.core.clock import today
from finsight.core.errors import NotFound
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.ledger.models import Posting
from finsight.security.deps import protected
from finsight.transactions import service as tx

router = APIRouter(dependencies=protected)


# ====================================================================== commitments
class CommitmentIn(In):
    kind: str
    label: str
    settlement_path: str
    cadence: str
    start_date: dt.date
    provider: str | None = None
    funding_account_id: uuid.UUID | None = None
    financing_account_id: uuid.UUID | None = None
    due_day: int | None = Field(None, ge=1, le=31)
    amount_kind: Literal["fixed", "variable", "schedule"] = "fixed"
    expected_amount: Money | None = None
    amount_min: Money | None = None
    amount_max: Money | None = None
    end_date: dt.date | None = None
    total_payments: int | None = Field(None, ge=1)
    category_code: str | None = None


@router.get("/commitments")
def list_commitments(db: DB):
    return commitments.summary(db, today())


@router.post("/commitments", status_code=201)
def create_commitment(body: CommitmentIn, db: DB):
    c = commitments.create(db, **body.model_dump())
    return commitments.view(db, c, today())


class CommitmentPatch(In):
    effective_from: dt.date | None = None
    label: str | None = None
    status: Literal["active", "paused", "completed", "cancelled"] | None = None
    end_date: dt.date | None = None
    cadence: str | None = None
    due_day: int | None = None
    expected_amount: Money | None = None
    amount_min: Money | None = None
    amount_max: Money | None = None


@router.patch("/commitments/{cid}")
def patch_commitment(cid: uuid.UUID, body: CommitmentPatch, db: DB):
    c = commitments.update(
        db, cid, effective_from=body.effective_from or today(), changes=body.model_dump(exclude={"effective_from"})
    )
    return commitments.view(db, c, today())


@router.get("/commitments/upcoming")
def upcoming(db: DB, days: int = Query(30, le=365)):
    return commitments.upcoming(db, today(), days)


@router.get("/commitments/{cid}")
def get_commitment(cid: uuid.UUID, db: DB):
    c = commitments.get(db, cid)
    return {**commitments.view(db, c, today()), "occurrences": commitments.occurrences(db, cid)}


class LinkIn(In):
    posting_id: uuid.UUID | None = None
    event_id: uuid.UUID | None = None
    amount: Money
    link_kind: Literal["charge", "payment", "fee", "refund", "early_settlement"] = "payment"


@router.post("/commitments/occurrences/{oid}/links", status_code=201)
def link_payment(oid: uuid.UUID, body: LinkIn, db: DB):
    pid = body.posting_id
    if pid is None and body.event_id:
        pj = tx.primary_journal(db, body.event_id)
        p = db.scalar(select(Posting).where(Posting.journal_id == pj.id, Posting.amount < 0).limit(1))
        if p is None:
            raise NotFound("posting_not_found", "Couldn't find the payment line.")
        pid = p.id
    commitments.link_payment(db, oid, posting_id=pid, amount=body.amount, link_kind=body.link_kind)
    from finsight.commitments.models import CommitmentOccurrence

    o = db.get(CommitmentOccurrence, oid)
    return {"occurrences": commitments.occurrences(db, o.commitment_id)}


@router.delete("/commitments/links/{link_id}")
def unlink_payment(link_id: uuid.UUID, db: DB):
    commitments.unlink(db, link_id)
    return {"ok": True}
