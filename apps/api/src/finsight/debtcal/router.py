"""HTTP routes: Universal debt repayment calendar."""

from fastapi import APIRouter, Query

from finsight.core.clock import today
from finsight.core.http import DB
from finsight.debtcal import service
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


@router.get("/debt-calendar")
def debt_calendar(db: DB, days: int = Query(60, ge=7, le=366)):
    return service.calendar(db, today(), days)
