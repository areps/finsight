"""HTTP routes: Loan contracts, disbursements, schedules, Islamic figures, asset values (Phase 4).

Included before the Phase 1 loans router so /loans/dashboard wins over /loans/{account_id}."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from finsight.accounts import service as accounts
from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.core.money import ZERO, Money
from finsight.loans import terms
from finsight.loans.models import CONTRACT_TYPES
from finsight.security.deps import protected

router = APIRouter(dependencies=protected)


@router.get("/loans/dashboard")
def dashboard(db: DB):
    return terms.dashboard(db, today())


@router.get("/loans/{account_id}/detail")
def detail(account_id: uuid.UUID, db: DB):
    return terms.loan_detail(db, terms._loan(db, account_id), today())


class TermsIn(In):
    lender: str | None = None
    lender_kind: Literal["bank", "non_bank", "employer", "govt", "family"] | None = None
    contract_type: Literal[CONTRACT_TYPES] | None = None  # type: ignore[valid-type]
    secured_by_account_id: uuid.UUID | None = None
    purchase_price: Money | None = None
    approved_amount: Money | None = None
    original_principal: Money | None = None
    rate_pct: Money | None = None
    rate_basis: Literal["reducing", "flat"] | None = None
    rate_kind: Literal["fixed", "floating"] | None = None
    reference_rate: Literal["SBR", "BR", "BLR"] | None = None
    spread_pct: Money | None = None
    tenure_months: int | None = Field(None, ge=1, le=600)
    instalment_amount: Money | None = None
    due_day: int | None = Field(None, ge=1, le=31)
    first_due_date: dt.date | None = None
    lock_in_until: dt.date | None = None
    flexi: bool | None = None
    payroll_deducted: bool | None = None
    units_financed: Money | None = None
    note: str | None = None


@router.put("/loans/{account_id}/terms")
def put_terms(account_id: uuid.UUID, body: TermsIn, db: DB):
    terms.set_terms(db, account_id, **body.model_dump(exclude_none=True))
    return terms.loan_detail(db, terms._loan(db, account_id), today())


class DisburseIn(In):
    date: dt.date
    principal: Money
    to_account_id: uuid.UUID
    upfront_fees: Money = ZERO
    note: str | None = None


@router.post("/loans/{account_id}/disbursements", status_code=201)
def disburse(account_id: uuid.UUID, body: DisburseIn, db: DB):
    terms.disburse(
        db,
        account_id,
        on=body.date,
        principal=body.principal,
        to_account_id=body.to_account_id,
        upfront_fees=body.upfront_fees,
        note=body.note,
    )
    return terms.loan_detail(db, terms._loan(db, account_id), today())


class ScheduleRowIn(In):
    due_date: dt.date
    principal: Money
    interest: Money = ZERO
    fee: Money = ZERO


@router.post("/loans/{account_id}/schedule/build")
def build_schedule(account_id: uuid.UUID, db: DB):
    terms.build_schedule(db, account_id)
    return terms.loan_detail(db, terms._loan(db, account_id), today())


@router.put("/loans/{account_id}/schedule")
def put_schedule(account_id: uuid.UUID, body: list[ScheduleRowIn], db: DB):
    terms.set_lender_schedule(db, account_id, [r.model_dump() for r in body])
    return terms.loan_detail(db, terms._loan(db, account_id), today())


class IbraIn(In):
    kind: Literal["monthly", "settlement"]
    amount: Money
    as_of: dt.date


@router.post("/loans/{account_id}/ibra", status_code=201)
def ibra(account_id: uuid.UUID, body: IbraIn, db: DB):
    terms.add_ibra(db, account_id, kind=body.kind, amount=body.amount, as_of=body.as_of)
    return terms.loan_detail(db, terms._loan(db, account_id), today())


class ValuationIn(In):
    value: Money
    as_of: dt.date
    note: str | None = None


@router.post("/accounts/{account_id}/valuations", status_code=201)
def valuation(account_id: uuid.UUID, body: ValuationIn, db: DB):
    terms.add_valuation(db, account_id, value=body.value, as_of=body.as_of, note=body.note)
    a = accounts.get_account(db, account_id)
    return terms.asset_value(db, a)


class AsbIn(In):
    date: dt.date
    amount: Money
    paid_to_account_id: uuid.UUID | None = None


@router.post("/accounts/{account_id}/distributions", status_code=201)
def distribution(account_id: uuid.UUID, body: AsbIn, db: DB):
    terms.asb_distribution(db, account_id, on=body.date, amount=body.amount, paid_to_account_id=body.paid_to_account_id)
    return terms.asset_value(db, accounts.get_account(db, account_id))
