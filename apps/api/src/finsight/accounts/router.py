"""HTTP routes: Accounts, account ledgers and reported figures."""

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts import service as accounts
from finsight.accounts.models import CreditCardProfile, FinancialAccount
from finsight.core.clock import today
from finsight.core.errors import Conflict
from finsight.core.http import DB, In
from finsight.core.money import ZERO, Money
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, LedgerAccount, Posting
from finsight.loans import service as loans
from finsight.security.deps import protected
from finsight.transactions.models import TransactionEvent

router = APIRouter(dependencies=protected)


# ====================================================================== accounts
class CardIn(In):
    credit_limit: Money | None = None
    statement_day: int | None = Field(None, ge=1, le=31)
    due_day: int | None = Field(None, ge=1, le=31)


class AccountIn(In):
    kind: Literal["bank", "cash", "ewallet", "credit_card", "loan", "bnpl", "investment", "property", "other"]
    nickname: str = Field(min_length=1, max_length=80)
    institution_id: uuid.UUID | None = None
    masked_number: str | None = Field(None, max_length=4)
    loan_type: str | None = None
    is_islamic: bool = False
    opening_balance: Money | None = None
    opening_date: dt.date | None = None
    card: CardIn | None = None


def account_out(db: Session, fa: FinancialAccount) -> dict:
    out = {
        "id": str(fa.id),
        "kind": fa.kind,
        "nickname": fa.nickname,
        "masked_number": fa.masked_number,
        "institution_id": str(fa.institution_id) if fa.institution_id else None,
        "is_liquid": fa.is_liquid,
        "loan_type": fa.loan_type,
        "is_islamic": fa.is_islamic,
        "archived": fa.archived,
        "balance": accounts.account_balance(db, fa),
        "ledger_code": db.get(LedgerAccount, fa.ledger_account_id).code,
    }
    if fa.is_liquid:
        free = ledger.balance(db, fa.ledger_account_id, free_only=True)
        out["spendable_balance"] = free
        out["set_aside"] = out["balance"] - free
    if fa.kind == "loan":
        out["loan"] = loans.loan_view(db, fa)
    if fa.kind in ("bank", "ewallet", "credit_card"):  # FR-DATA-01/02: freshness and statement-verified status
        from finsight.imports.completeness import account_status

        out["data"] = account_status(db, fa, today())
    if fa.kind == "credit_card":
        p = db.get(CreditCardProfile, fa.id)
        out["card"] = (
            {"credit_limit": p.credit_limit, "statement_day": p.statement_day, "due_day": p.due_day} if p else None
        )
    return out


@router.get("/accounts")
def list_accounts(db: DB, include_archived: bool = False):
    q = select(FinancialAccount).order_by(FinancialAccount.kind, FinancialAccount.nickname)
    if not include_archived:
        q = q.where(FinancialAccount.archived.is_(False))
    return [account_out(db, fa) for fa in db.scalars(q)]


@router.post("/accounts", status_code=201)
def create_account(body: AccountIn, db: DB):
    fa = accounts.create_account(
        db,
        kind=body.kind,
        nickname=body.nickname,
        institution_id=body.institution_id,
        masked_number=body.masked_number,
        loan_type=body.loan_type,
        is_islamic=body.is_islamic,
        opening_balance=body.opening_balance,
        opening_date=body.opening_date or today(),
        card=body.card.model_dump() if body.card else None,
    )
    return account_out(db, fa)


@router.get("/accounts/{account_id}")
def get_account_(account_id: uuid.UUID, db: DB):
    return account_out(db, accounts.get_account(db, account_id))


class AccountPatch(In):
    nickname: str | None = None
    masked_number: str | None = None
    archived: bool | None = None
    card: CardIn | None = None


@router.patch("/accounts/{account_id}")
def patch_account(account_id: uuid.UUID, body: AccountPatch, db: DB):
    fa = accounts.get_account(db, account_id)
    if body.nickname:
        fa.nickname = body.nickname
    if body.masked_number is not None:
        fa.masked_number = body.masked_number or None
    if body.archived is not None:
        if body.archived and accounts.account_balance(db, fa) != ZERO:
            raise Conflict("balance_not_zero", "Bring the balance to zero before archiving this account.")
        fa.archived = body.archived
    if body.card and fa.kind == "credit_card":
        p = db.get(CreditCardProfile, fa.id)
        for k, v in body.card.model_dump(exclude_none=True).items():
            setattr(p, k, v)
    db.flush()
    return account_out(db, fa)


@router.get("/accounts/{account_id}/ledger")
def account_ledger(account_id: uuid.UUID, db: DB, limit: int = Query(200, le=1000)):
    fa = accounts.get_account(db, account_id)
    rows = db.execute(
        select(Posting, Journal)
        .join(Journal)
        .where(Posting.ledger_account_id == fa.ledger_account_id)
        .order_by(Journal.effective_date, Journal.posted_at, Posting.id)
    )
    running = ZERO
    out = []
    sign = -1 if accounts.is_liability(fa) else 1
    for p, j in rows:
        running += p.amount * sign
        ev = db.get(TransactionEvent, p.event_id) if p.event_id else None
        out.append(
            {
                "date": j.effective_date.isoformat(),
                "journal_id": str(j.id),
                "kind": j.kind,
                "memo": ev.description if ev else j.memo,
                "amount": p.amount * sign,
                "running_balance": running,
                "line_role": p.line_role,
                "set_aside": p.fund_id is not None,
                "event_id": str(p.event_id) if p.event_id else None,
            }
        )
    return out[-limit:]


class ReportedIn(In):
    kind: Literal[
        "current_outstanding",
        "statement_balance",
        "lender_outstanding",
        "settlement_quote",
        "contractual_obligation",
        "unbilled_charges",
    ]
    amount: Money
    as_of: dt.date
    note: str | None = None


@router.post("/accounts/{account_id}/reported-figures", status_code=201)
def add_reported(account_id: uuid.UUID, body: ReportedIn, db: DB):
    accounts.get_account(db, account_id)
    rf = accounts.add_reported_figure(
        db, kind=body.kind, amount=body.amount, as_of=body.as_of, account_id=account_id, note=body.note
    )
    return {"id": str(rf.id), "kind": rf.kind, "amount": rf.amount, "as_of": rf.as_of.isoformat()}
