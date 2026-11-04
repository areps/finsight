"""Phase 5a routes: read-only projections (nothing here writes financial data)."""

import uuid
from datetime import date as Date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field

from finsight.accounts.service import get_account
from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.forecast import service
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


@router.get("/forecast")
def forecast(db: DB, days: int = Query(60, ge=1, le=120), card_payments: Literal["full", "minimum"] = "full"):
    return service.forecast(db, today(), days, card_payments=card_payments)


@router.get("/forecast/until-payday")
def until_payday(db: DB):
    return service.until_payday(db, today())


class AffordIn(In):
    amount: Money = Field(gt=Decimal("0"))
    method: Literal["cash", "card", "bnpl", "epp"]
    account_id: uuid.UUID | None = None
    instalments: int | None = Field(None, ge=2, le=60)
    first_due: Date | None = None


@router.post("/forecast/afford")
def afford(body: AffordIn, db: DB):
    return service.afford(
        db,
        today(),
        amount=body.amount,
        method=body.method,
        account_id=body.account_id,
        instalments=body.instalments,
        first_due=body.first_due,
    )


@router.get("/forecast/debt-service")
def debt_service(db: DB):
    return service.debt_service(db, today())


@router.get("/forecast/minimum-only/{card_id}")
def minimum_only(card_id: uuid.UUID, db: DB):
    return service.minimum_only(db, get_account(db, card_id), today())


@router.get("/health-metrics")
def health(db: DB):
    return service.snapshot_health(db, today())


@router.get("/income/salary-dashboard")
def salary_dashboard(db: DB):
    return service.salary_dashboard(db)
