"""HTTP routes: BNPL purchases and instalments."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from finsight.bnpl import service as bnpl
from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.core.money import ZERO, Money
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


class SchedIn(In):
    due_date: dt.date
    amount: Money


class PlanIn(In):
    account_id: uuid.UUID
    provider: str
    purchase_date: dt.date
    purchase_amount: Money
    count: int | None = Field(None, ge=1, le=60)
    first_due_date: dt.date | None = None
    cadence: Literal["weekly", "fortnightly", "monthly", "irregular"] = "monthly"
    down_payment: Money = ZERO
    down_payment_from_id: uuid.UUID | None = None
    fee_total: Money = ZERO
    merchant: str | None = None
    category_code: str | None = None
    schedule: list[SchedIn] | None = None


@router.get("/bnpl")
def overview(db: DB):
    return bnpl.overview(db, today())


@router.post("/bnpl", status_code=201)
def create(body: PlanIn, db: DB):
    data = body.model_dump(exclude={"schedule"})
    data["schedule"] = [s.model_dump() for s in body.schedule] if body.schedule else None
    return bnpl.plan_view(db, bnpl.create_plan(db, **data), today())


@router.get("/bnpl/{plan_id}")
def get(plan_id: uuid.UUID, db: DB):
    return bnpl.plan_view(db, bnpl.get_plan(db, plan_id), today())


class PayIn(In):
    from_account_id: uuid.UUID
    date: dt.date | None = None


@router.post("/bnpl/instalments/{instalment_id}/pay")
def pay(instalment_id: uuid.UUID, body: PayIn, db: DB):
    inst = bnpl.pay_instalment(db, instalment_id, on=body.date or today(), from_account_id=body.from_account_id)
    return bnpl.plan_view(db, bnpl.get_plan(db, inst.plan_id), today())


class LateIn(In):
    amount: Money
    date: dt.date | None = None


@router.post("/bnpl/{plan_id}/late-fee", status_code=201)
def late(plan_id: uuid.UUID, body: LateIn, db: DB):
    bnpl.late_fee(db, plan_id, on=body.date or today(), amount=body.amount)
    return bnpl.plan_view(db, bnpl.get_plan(db, plan_id), today())
