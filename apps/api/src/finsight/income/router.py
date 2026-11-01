"""HTTP routes: Income sources, pay records and EPF reconciliation."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.income import service as income
from finsight.income.models import IncomeRecord, IncomeSource
from finsight.ledger import service as ledger
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


# ====================================================================== income
class SourceIn(In):
    name: str
    kind: str = "salary"
    employer: str | None = None
    deposit_account_id: uuid.UUID | None = None
    payday_day: int | None = Field(None, ge=1, le=31)
    worker_status: Literal["local", "foreign", "unknown"] = "unknown"
    skbbk_participation: Literal["opted_in", "opted_out", "unknown", "mandatory"] = "unknown"


def source_out(db: Session, s: IncomeSource) -> dict:
    st = income.status_on(db, s.id, today())
    return {
        "id": str(s.id),
        "name": s.name,
        "kind": s.kind,
        "deposit_account_id": str(s.deposit_account_id) if s.deposit_account_id else None,
        "payday_day": (s.payday_rule or {}).get("day"),
        "worker_status": st.worker_status if st else "unknown",
        "skbbk_participation": st.skbbk_participation if st else "unknown",
    }


@router.get("/income-sources")
def list_sources(db: DB):
    return [source_out(db, s) for s in db.scalars(select(IncomeSource).where(IncomeSource.archived.is_(False)))]


@router.post("/income-sources", status_code=201)
def create_source(body: SourceIn, db: DB):
    s = income.create_source(
        db,
        name=body.name,
        kind=body.kind,
        employer=body.employer,
        deposit_account_id=body.deposit_account_id,
        payday_rule={"day": body.payday_day} if body.payday_day else None,
        worker_status=body.worker_status,
        skbbk_participation=body.skbbk_participation,
    )
    return source_out(db, s)


class SourcePatch(In):
    name: str | None = None
    deposit_account_id: uuid.UUID | None = None
    payday_day: int | None = Field(None, ge=0, le=31)
    worker_status: Literal["local", "foreign", "unknown"] | None = None
    skbbk_participation: Literal["opted_in", "opted_out", "unknown", "mandatory"] | None = None
    effective_from: dt.date | None = None


@router.patch("/income-sources/{source_id}")
def patch_source(source_id: uuid.UUID, body: SourcePatch, db: DB):
    s = income.get_source(db, source_id)
    if body.name:
        s.name = body.name
    if body.deposit_account_id:
        s.deposit_account_id = body.deposit_account_id
    if body.payday_day is not None:
        s.payday_rule = {"day": body.payday_day} if body.payday_day else None
    if body.worker_status or body.skbbk_participation:
        cur = income.status_on(db, s.id, body.effective_from or today())
        income.set_status(
            db,
            s.id,
            body.effective_from or today(),
            body.worker_status or (cur.worker_status if cur else "unknown"),
            body.skbbk_participation or (cur.skbbk_participation if cur else "unknown"),
        )
    db.flush()
    return source_out(db, s)


class LineIn(In):
    type: str
    amount: Money
    loan_account_id: uuid.UUID | None = None  # only for type 'loan_repayment' (FR-LOAN-15)


class BreakdownIn(In):
    earnings: list[LineIn]
    employee_deductions: list[LineIn] = []
    employer_contributions: list[LineIn] = []
    stated_net: Money | None = None
    date: dt.date | None = None


class DepositIn(In):
    account_id: uuid.UUID
    date: dt.date
    amount: Money


class RecordIn(In):
    income_source_id: uuid.UUID
    pay_period_start: dt.date
    pay_period_end: dt.date
    deposit: DepositIn | None = None
    breakdown: BreakdownIn | None = None


def _bd(b: BreakdownIn) -> dict:
    d = b.model_dump()
    return d


@router.post("/income-records", status_code=201)
def create_record(body: RecordIn, db: DB):
    rec = income.create_record(
        db,
        source_id=body.income_source_id,
        period_start=body.pay_period_start,
        period_end=body.pay_period_end,
        deposit=body.deposit.model_dump() if body.deposit else None,
        breakdown=_bd(body.breakdown) if body.breakdown else None,
    )
    return income.record_view(db, rec)


@router.patch("/income-records/{record_id}/breakdown")
def put_breakdown(record_id: uuid.UUID, body: BreakdownIn, db: DB):
    before = _liquid_snapshot(db)
    rec = income.add_breakdown(db, record_id, _bd(body))
    after = _liquid_snapshot(db)
    return {
        **income.record_view(db, rec),
        "cash_lines_touched": 0 if before == after else None,
        "income_counted_once": True,
    }


def _liquid_snapshot(db: Session) -> dict:
    return {
        fa.id: ledger.balance(db, fa.ledger_account_id)
        for fa in db.scalars(select(FinancialAccount).where(FinancialAccount.is_liquid.is_(True)))
    }


@router.post("/income-records/{record_id}/deposit")
def link_deposit(record_id: uuid.UUID, body: DepositIn, db: DB):
    rec = income.link_deposit(db, record_id, body.model_dump())
    return income.record_view(db, rec)


class ZakatIn(In):
    rebate_eligible: bool


@router.post("/income-records/{record_id}/zakat")
def confirm_zakat(record_id: uuid.UUID, body: ZakatIn, db: DB):
    return income.record_view(db, income.confirm_zakat_rebate(db, record_id, body.rebate_eligible))


@router.get("/income-records")
def list_records(db: DB, source_id: uuid.UUID | None = None):
    q = select(IncomeRecord).order_by(IncomeRecord.pay_period_start.desc())
    if source_id:
        q = q.where(IncomeRecord.income_source_id == source_id)
    return [income.record_view(db, r) for r in db.scalars(q)]


# ====================================================================== retirement (EPF)
@router.get("/retirement/epf")
def epf(db: DB):
    return income.epf_status(db)


class Evidence(In):
    user_confirmed: bool | None = None
    statement_reference: str | None = None
    document_id: uuid.UUID | None = None


class Explanation(In):
    kind: Literal[
        "employer_contributions",
        "dividend",
        "withdrawal",
        "transfer_in",
        "transfer_out",
        "pre_finsight_opening",
        "other_adjustment",
    ]
    amount: Money
    date: dt.date | None = None
    evidence: Evidence | None = None
    reason: str | None = None
    to_account_id: uuid.UUID | None = None


class EpfIn(In):
    official_balance: Money
    as_of: dt.date
    explained: list[Explanation] = []


@router.post("/retirement/epf/reconcile")
def epf_reconcile(body: EpfIn, db: DB):
    return income.epf_reconcile(
        db,
        official_balance=body.official_balance,
        as_of=body.as_of,
        explained=[
            {**e.model_dump(), "evidence": e.evidence.model_dump() if e.evidence else None} for e in body.explained
        ],
    )
