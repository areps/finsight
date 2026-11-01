"""HTTP routes: Reports and ledger inspection."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from sqlalchemy import select

from finsight.core.clock import today
from finsight.core.errors import NotFound
from finsight.core.http import DB
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, LedgerAccount
from finsight.reports import service as reports
from finsight.security.deps import protected
from finsight.settings import service as settings
from finsight.settings.router import completeness

router = APIRouter(dependencies=protected)


# ====================================================================== reports & ledger
@router.get("/reports/position")
def report_position(db: DB, as_of: dt.date | None = None):
    out = reports.position(db, as_of or today())
    out["completeness"] = completeness(db)
    return out


@router.get("/reports/period")
def report_period(db: DB, period: Literal["calendar", "salary_cycle"] | None = None, anchor: str | None = None):
    kind = period or settings.get_setting(db, "reporting_period")
    a = anchor or today().strftime("%Y-%m")
    start, end = settings.resolve_period(db, kind, a)
    return {"kind": kind, **reports.period_report(db, start, end)}


@router.get("/ledger/accounts")
def chart(db: DB):
    bal = ledger.balances_by_account(db)
    return [
        {"code": a.code, "name": a.name, "class": a.cls, "is_leaf": a.is_leaf, "balance": bal.get(a.id, ZERO)}
        for a in db.scalars(select(LedgerAccount).order_by(LedgerAccount.code))
    ]


@router.get("/ledger/journals/{journal_id}")
def journal(journal_id: uuid.UUID, db: DB):
    j = db.get(Journal, journal_id)
    if j is None:
        raise NotFound("journal_not_found", "That journal doesn't exist.")
    return {
        "id": str(j.id),
        "kind": j.kind,
        "date": j.effective_date.isoformat(),
        "memo": j.memo,
        "reverses": str(j.reverses_journal_id) if j.reverses_journal_id else None,
        "corrects": str(j.corrects_journal_id) if j.corrects_journal_id else None,
        "lines": ledger.journal_lines(db, j.id),
    }
