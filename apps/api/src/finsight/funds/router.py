"""HTTP routes: Money set aside: unresolved, held for others, earmarked."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import ConfigDict, Field

from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.funds import service as funds
from finsight.security.deps import protected
from finsight.transactions.router import event_out

router = APIRouter(dependencies=protected)


# ====================================================================== funds (money set aside)
@router.get("/funds")
def list_funds(db: DB, status: str | None = "open"):
    return funds.list_funds(db, status)


class OutflowIn(In):
    posting_id: str
    as_: Literal["on_behalf", "my_expense"] = Field(alias="as")
    category_code: str | None = None
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ClassifyIn(In):
    as_: Literal["held_for_others", "owned_gift_earmarked", "owned_gift_free", "income", "loan", "reimbursement"] = (
        Field(alias="as")
    )
    amount: Money | None = None
    person: str | None = None
    purpose_label: str | None = None
    income_code: str | None = None
    loan_account_id: uuid.UUID | None = None
    outflows: list[OutflowIn] | None = None
    date: dt.date | None = None
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


@router.post("/funds/{fund_id}/classify")
def classify(fund_id: uuid.UUID, body: ClassifyIn, db: DB):
    ev, j, nf = funds.classify(
        db,
        fund_id,
        on=body.date or today(),
        as_=body.as_,
        amount=body.amount,
        person=body.person,
        purpose_label=body.purpose_label,
        income_code=body.income_code,
        loan_account_id=body.loan_account_id,
        outflows=[
            {"posting_id": o.posting_id, "as": o.as_, "category_code": o.category_code} for o in body.outflows or []
        ],
    )
    return {
        "event": event_out(db, ev, detail=True),
        "new_fund_id": str(nf.id) if nf else None,
        "cash_lines_touched": 0,
        "funds": funds.list_funds(db, None),
    }


class FundSpendIn(In):
    date: dt.date
    amount: Money
    from_account_id: uuid.UUID
    description: str
    category_code: str | None = None
    merchant: str | None = None


@router.post("/funds/{fund_id}/spend", status_code=201)
def fund_spend(fund_id: uuid.UUID, body: FundSpendIn, db: DB):
    ev, _ = funds.spend_from_fund(
        db,
        fund_id,
        on=body.date,
        amount=body.amount,
        from_account_id=body.from_account_id,
        description=body.description,
        category_code=body.category_code,
        merchant=body.merchant,
    )
    return event_out(db, ev, detail=True)


class AmountIn(In):
    amount: Money | None = None
    date: dt.date | None = None


@router.post("/funds/{fund_id}/release")
def fund_release(fund_id: uuid.UUID, body: AmountIn, db: DB):
    ev, _ = funds.release(db, fund_id, on=body.date or today(), amount=body.amount)
    return event_out(db, ev, detail=True)


class ReturnIn(In):
    amount: Money
    from_account_id: uuid.UUID
    date: dt.date | None = None


@router.post("/funds/{fund_id}/return")
def fund_return(fund_id: uuid.UUID, body: ReturnIn, db: DB):
    ev, _ = funds.return_money(
        db, fund_id, on=body.date or today(), amount=body.amount, from_account_id=body.from_account_id
    )
    return event_out(db, ev, detail=True)


class EarmarkIn(In):
    account_id: uuid.UUID
    amount: Money
    label: str
    date: dt.date | None = None


@router.post("/funds/earmark", status_code=201)
def earmark(body: EarmarkIn, db: DB):
    f, ev, _ = funds.earmark_own(
        db, on=body.date or today(), account_id=body.account_id, amount=body.amount, label=body.label
    )
    return {"fund_id": str(f.id), "event": event_out(db, ev)}
