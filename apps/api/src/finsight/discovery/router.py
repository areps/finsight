"""HTTP routes: discovered commitments review (FR-COM-10)."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter

from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.discovery import service
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


@router.post("/commitments/discovery/run")
def run(db: DB):
    return service.run(db, today())


@router.get("/commitments/discovery/candidates")
def candidates(db: DB, status: str = "new"):
    return service.list_candidates(db, status)


class ConfirmIn(In):
    label: str | None = None
    kind: str | None = None
    cadence: str | None = None
    provider: str | None = None
    funding_account_id: uuid.UUID | None = None
    due_day: int | None = None
    amount_kind: Literal["fixed", "variable"] | None = None
    expected_amount: str | None = None
    amount_min: str | None = None
    amount_max: str | None = None
    total_payments: int | None = None
    category_code: str | None = None
    start_date: dt.date | None = None


@router.post("/commitments/discovery/candidates/{cid}/confirm")
def confirm(cid: uuid.UUID, db: DB, body: ConfirmIn | None = None):
    return service.confirm(db, cid, body.model_dump(exclude_none=True) if body else {}, today())


class MergeIn(In):
    commitment_id: uuid.UUID


@router.post("/commitments/discovery/candidates/{cid}/merge")
def merge(cid: uuid.UUID, body: MergeIn, db: DB):
    return service.merge(db, cid, body.commitment_id)


@router.post("/commitments/discovery/candidates/{cid}/one-time")
def one_time(cid: uuid.UUID, db: DB):
    return service.one_time(db, cid)


@router.post("/commitments/discovery/candidates/{cid}/habit")
def habit(cid: uuid.UUID, db: DB):
    return service.habit(db, cid)


@router.post("/commitments/discovery/candidates/{cid}/dismiss")
def dismiss(cid: uuid.UUID, db: DB):
    return service.dismiss(db, cid)


class IgnoreIn(In):
    scope: Literal["merchant", "pattern"] = "merchant"


@router.post("/commitments/discovery/candidates/{cid}/ignore")
def ignore(cid: uuid.UUID, body: IgnoreIn, db: DB):
    return service.ignore(db, cid, body.scope)


@router.get("/commitments/discovery/habits")
def habits(db: DB):
    return service.habits(db)
