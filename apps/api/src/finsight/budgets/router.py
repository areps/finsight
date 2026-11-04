"""Phase 5b routes: budgets, savings goals, alerts, reviews and what-if scenarios. Scenarios never persist."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field

from finsight.budgets import alerts, reviews, service
from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.forecast import scenarios
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


@router.get("/budgets")
def list_budgets(db: DB):
    return {"budgets": service.budgets(db, today()), "suggestions": service.suggestions(db, today())}


class BudgetIn(In):
    category_code: str
    amount: Money = Field(gt=Decimal("0"))
    period_kind: Literal["calendar", "salary_cycle"] = "calendar"


@router.put("/budgets")
def set_budget(body: BudgetIn, db: DB):
    b = service.set_budget(db, category_code=body.category_code, amount=body.amount, period_kind=body.period_kind)
    return service.budget_status(db, b, today())


@router.delete("/budgets/{bid}", status_code=204)
def delete_budget(bid: uuid.UUID, db: DB):
    service.delete_budget(db, bid)


@router.get("/goals")
def list_goals(db: DB):
    return service.goals(db, today())


class GoalIn(In):
    name: str = Field(min_length=1, max_length=80)
    target_amount: Money = Field(gt=Decimal("0"))
    target_date: dt.date | None = None
    fund_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None
    allocated_amount: Money | None = Field(None, gt=Decimal("0"))


@router.post("/goals", status_code=201)
def create_goal(body: GoalIn, db: DB):
    g = service.create_goal(db, **body.model_dump())
    return service.goal_status(db, g, today())


@router.post("/goals/{gid}/close", status_code=204)
def close_goal(gid: uuid.UUID, db: DB):
    service.close_goal(db, gid)


@router.get("/alerts")
def list_alerts(db: DB):
    return alerts.sync(db, today())


@router.post("/alerts/{aid}/dismiss", status_code=204)
def dismiss_alert(aid: uuid.UUID, db: DB):
    alerts.dismiss(db, aid)


@router.post("/alerts/seen", status_code=204)
def alerts_seen(db: DB):
    alerts.mark_seen(db)


@router.get("/reviews")
def get_review(db: DB, kind: Literal["month", "quarter", "year"] = "month", ref: dt.date | None = Query(None)):
    return reviews.review(db, kind, ref or today(), today())


class ScenarioIn(In):
    kind: Literal[
        "pay_cards_in_full", "pay_minimum_only", "cancel_commitments", "extra_debt_payment", "cut_discretionary"
    ]
    params: dict = Field(default_factory=dict)


@router.post("/scenarios")
def run_scenario(body: ScenarioIn, db: DB):
    return scenarios.run(db, today(), body.kind, body.params)
