"""HTTP routes: Card instalment plans (EPP / IPP / balance transfer / cash instalment / ABC)."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field

from finsight.cards.models import CardCycle
from finsight.core.errors import NotFound
from finsight.core.http import DB, In
from finsight.core.money import ZERO, Money
from finsight.instalments import service as plans
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


class PurchaseIn(In):
    date: dt.date | None = None
    category_code: str | None = None
    description: str | None = None


class PlanIn(In):
    kind: Literal["epp", "ipp", "bt", "cash", "abc"]
    card_id: uuid.UUID
    label: str
    principal: Money
    tenure: int = Field(ge=1, le=plans.MAX_TENURE)
    conversion_date: dt.date
    first_billing_date: dt.date
    interest_total: Money = ZERO
    fee_total: Money = ZERO
    upfront_fee: Money = ZERO
    rate_pct: Money | None = None
    merchant: str | None = None
    origin_event_id: uuid.UUID | None = None
    source_account_id: uuid.UUID | None = None
    record_purchase: PurchaseIn | None = None


@router.get("/instalments")
def list_plans(db: DB, card_id: uuid.UUID | None = None, include_done: bool = False):
    return plans.list_plans(db, card_id, include_done)


@router.post("/instalments", status_code=201)
def create_plan(body: PlanIn, db: DB):
    data = body.model_dump(exclude={"record_purchase"})
    data["record_purchase"] = body.record_purchase.model_dump(exclude_none=True) if body.record_purchase else None
    return plans.plan_view(db, plans.create_plan(db, **data))


@router.get("/instalments/detect")
def detect(db: DB, statement_id: uuid.UUID = Query(...)):
    return plans.detect_from_statement(db, statement_id)


class ConfirmIn(In):
    card_id: uuid.UUID
    kind: Literal["epp", "ipp", "bt", "abc"]
    label: str
    instalment_no: int = Field(ge=1, le=plans.MAX_TENURE)
    tenure: int = Field(ge=1, le=plans.MAX_TENURE)
    billing_date: dt.date
    principal: Money
    interest_total: Money = ZERO
    fee_total: Money = ZERO
    rate_pct: Money | None = None


@router.post("/instalments/detect/confirm", status_code=201)
def confirm(body: ConfirmIn, db: DB):
    return plans.plan_view(db, plans.confirm_detected(db, **body.model_dump()))


@router.get("/instalments/{plan_id}")
def get_plan(plan_id: uuid.UUID, db: DB):
    return plans.plan_view(db, plans.get_plan(db, plan_id))


@router.delete("/instalments/{plan_id}")
def cancel(plan_id: uuid.UUID, db: DB):
    return plans.plan_view(db, plans.cancel_plan(db, plan_id))


@router.post("/instalments/{plan_id}/charges/{instalment_no}", status_code=201)
def post_charges(plan_id: uuid.UUID, instalment_no: int, db: DB):
    plans.post_charges(db, plan_id, instalment_no)
    return plans.plan_view(db, plans.get_plan(db, plan_id))


class BillIn(In):
    post_charges: bool = False


@router.post("/cards/{card_id}/cycles/{cycle_id}/bill-instalments")
def bill(card_id: uuid.UUID, cycle_id: uuid.UUID, body: BillIn, db: DB):
    c = db.get(CardCycle, cycle_id)
    if c is None or c.card_account_id != card_id:
        raise NotFound("cycle_not_found", "That statement doesn't exist for this card.")
    return {
        "billed": plans.bill_due(db, card_id, c, post_charges=body.post_charges),
        "inside_statement": plans.cycle_instalments(db, c),
    }
