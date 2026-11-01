"""HTTP routes: Loans: payments awaiting allocation, allocations, accruals."""

import datetime as dt
import uuid

from fastapi import APIRouter
from sqlalchemy import select

from finsight.accounts import service as accounts
from finsight.accounts.models import FinancialAccount
from finsight.core.clock import today
from finsight.core.http import DB, In
from finsight.core.money import Money
from finsight.loans import service as loans
from finsight.security.deps import protected
from finsight.transactions.router import Split

router = APIRouter(dependencies=protected)


# ====================================================================== loans
@router.get("/loans")
def list_loans(db: DB):
    return [
        loans.loan_view(db, fa)
        for fa in db.scalars(
            select(FinancialAccount).where(FinancialAccount.kind == "loan", FinancialAccount.archived.is_(False))
        )
    ]


@router.get("/loans/{account_id}")
def get_loan(account_id: uuid.UUID, db: DB):
    return loans.loan_view(db, accounts.get_account(db, account_id))


class AllocIn(In):
    split: Split
    date: dt.date | None = None
    note: str | None = None


@router.post("/loans/{account_id}/allocations")
def allocate_loan(account_id: uuid.UUID, body: AllocIn, db: DB):
    ev, _ = loans.allocate(
        db,
        on=body.date or today(),
        loan_account_id=account_id,
        split=body.split.model_dump(exclude_none=True),
        note=body.note,
    )
    return {"loan": loans.loan_view(db, accounts.get_account(db, account_id)), "cash_lines_touched": 0}


class AccrueIn(In):
    amount: Money
    date: dt.date


@router.post("/loans/{account_id}/accruals")
def accrue_loan(account_id: uuid.UUID, body: AccrueIn, db: DB):
    loans.accrue(db, on=body.date, loan_account_id=account_id, amount=body.amount)
    return loans.loan_view(db, accounts.get_account(db, account_id))
