"""HTTP routes: spending dashboard, merchant rules, explanations, cash flow."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from finsight.core.clock import today
from finsight.core.errors import AppError
from finsight.core.http import DB, In
from finsight.security.deps import protected
from finsight.spending import cashflow, service
from finsight.transactions import service as tx

router = APIRouter(dependencies=protected)


@router.get("/spending/month")
def month(db: DB, month: str | None = None, compare: bool = True):
    m = month or today().strftime("%Y-%m")
    return service.compare(db, m, today=today()) if compare else service.month_view(db, m, today=today())


class RuleIn(In):
    merchant: str = Field(min_length=2)
    category_code: str


@router.get("/spending/merchant-rules")
def list_rules(db: DB):
    return service.rules(db)


@router.post("/spending/merchant-rules", status_code=201)
def add_rule(body: RuleIn, db: DB):
    r = service.remember(db, body.merchant, body.category_code)
    return {"id": str(r.id), "merchant_key": r.merchant_key, "category_code": r.category_code}


@router.delete("/spending/merchant-rules/{rule_id}")
def delete_rule(rule_id: uuid.UUID, db: DB):
    service.forget(db, rule_id)
    return {"ok": True}


@router.get("/spending/classify")
def classify(db: DB, description: str, merchant: str | None = None):
    return service.classify(db, description, merchant)


class CategorizeIn(In):
    category_code: str
    remember: bool = True
    date: dt.date | None = None


@router.post("/spending/transactions/{event_id}/category")
def set_category(event_id: uuid.UUID, body: CategorizeIn, db: DB):
    """Override the category (FR-TXN-04); optionally remember it for this merchant."""
    ev = tx.get_event(db, event_id)
    changed = True
    try:
        tx.recategorise(db, event_id, body.category_code, body.date or today())
    except AppError as e:  # already in that category: still allowed to remember the rule
        if e.code != "nothing_to_change":
            raise
        changed = False
    rule = service.learn_from_event(db, ev, body.category_code) if body.remember else None
    return {"changed": changed, "remembered": rule is not None}


@router.get("/spending/transactions/{event_id}/explain")
def explain(event_id: uuid.UUID, db: DB):
    return service.explain(db, tx.get_event(db, event_id))


@router.get("/cash-flow")
def cash_flow(db: DB, period: Literal["calendar", "salary_cycle"] | None = None, anchor: str | None = None):
    return cashflow.report(db, period, anchor, today())


_ = dt
