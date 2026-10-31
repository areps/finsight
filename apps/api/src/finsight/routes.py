"""HTTP layer: thin validation → service → response. All routes require a session + CSRF on writes."""

import datetime as dt
import hashlib
import json
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from finsight.accounts import service as accounts
from finsight.accounts.models import CreditCardProfile, FinancialAccount, Institution
from finsight.cards import service as cards
from finsight.commitments import service as commitments
from finsight.commitments.models import Commitment
from finsight.core.db import get_db
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO, Money
from finsight.funds import service as funds
from finsight.income import service as income
from finsight.income.models import IncomeRecord, IncomeSource
from finsight.ledger import service as ledger
from finsight.ledger.chart import SPENDING_CATEGORIES
from finsight.ledger.models import Journal, LedgerAccount, Posting
from finsight.loans import service as loans
from finsight.reports import service as reports
from finsight.security.deps import protected
from finsight.settings import service as settings
from finsight.transactions import service as tx
from finsight.transactions.models import EventJournalLink, EventPortion, IdempotencyRecord, TransactionEvent

router = APIRouter(dependencies=protected)
DB = Annotated[Session, Depends(get_db)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


from finsight.core.clock import today  # noqa: E402


def _enc(x):
    return jsonable_encoder(x, custom_encoder={})


# ====================================================================== settings & onboarding
@router.get("/settings")
def get_settings_(db: DB):
    return settings.all_settings(db)


@router.patch("/settings")
def patch_settings_(body: dict, db: DB):
    body.pop("ai_enabled", None)
    return settings.patch_settings(db, body)


@router.get("/onboarding")
def get_onboarding(db: DB):
    return {"steps": settings.onboarding(db), "completeness": completeness(db)}


class OnbIn(In):
    status: Literal["pending", "done", "skipped"]


@router.put("/onboarding/{step}")
def put_onboarding(step: str, body: OnbIn, db: DB):
    return {"steps": settings.set_onboarding(db, step, body.status)}


def completeness(db: Session) -> list[dict]:
    kinds = {k for (k,) in db.execute(select(FinancialAccount.kind).where(FinancialAccount.archived.is_(False)))}
    out = []
    if not kinds & {"bank", "ewallet", "cash"}:
        out.append(
            {
                "key": "no_cash_accounts",
                "message": "Add your bank or eWallet accounts to see your real money.",
                "action": "/accounts/new",
            }
        )
    if "credit_card" not in kinds:
        out.append(
            {
                "key": "no_cards",
                "message": "Add your credit cards to see how much you owe and what's due.",
                "action": "/accounts/new?kind=credit_card",
            }
        )
    if not db.scalar(select(IncomeSource.id).limit(1)):
        out.append(
            {
                "key": "no_income",
                "message": "Add your salary so Finsight can tell what you take home.",
                "action": "/income",
            }
        )
    if "loan" in kinds and "property" not in kinds:
        out.append(
            {
                "key": "no_property",
                "message": "Add your property value to see your housing equity.",
                "action": "/accounts/new?kind=property",
            }
        )
    return out


@router.get("/institutions")
def list_institutions(db: DB, kind: str | None = None):
    q = select(Institution).order_by(Institution.name)
    if kind:
        q = q.where(Institution.kind == kind)
    return [{"id": str(i.id), "code": i.code, "name": i.name, "kind": i.kind} for i in db.scalars(q)]


@router.get("/categories")
def list_categories(db: DB):
    rows = db.scalars(
        select(LedgerAccount).where(LedgerAccount.code.in_(SPENDING_CATEGORIES)).order_by(LedgerAccount.code)
    )
    return [{"code": a.code, "name": a.name} for a in rows]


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


# ====================================================================== transactions
class Other(In):
    name: str = Field(min_length=1)
    amount: Money


class Settle(In):
    portion_id: uuid.UUID
    amount: Money


class CardAlloc(In):
    card_cycle_id: uuid.UUID
    amount: Money


class Split(In):
    principal: Money | None = None
    interest_profit: Money | None = None
    accrued: Money | None = None
    fees: Money | None = None


class TxIn(In):
    kind: Literal[
        "spend",
        "refund",
        "transfer",
        "ewallet_reload",
        "card_repayment",
        "shared_purchase",
        "reimbursement_received",
        "money_received_unknown",
        "income_other",
        "loan_repayment",
        "opening_balance",
    ]
    date: dt.date
    amount: Money
    description: str | None = None
    merchant: str | None = None
    category_code: str | None = None
    category_tag: str | None = None
    from_account_id: uuid.UUID | None = None
    to_account_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None
    fee: Money | None = None
    my_share: Money | None = None
    others: list[Other] | None = None
    counterparty_id: uuid.UUID | None = None
    settles: list[Settle] | None = None
    from_name: str | None = None
    income_code: str | None = None
    split: Split | None = None
    allocations: list[CardAlloc] | None = None


def _dispatch(db: Session, b: TxIn):
    d = b.description or ""
    match b.kind:
        case "spend":
            return tx.spend(
                db,
                on=b.date,
                amount=b.amount,
                from_account_id=b.from_account_id,
                category_code=b.category_code,
                description=d or (b.merchant or "Purchase"),
                merchant=b.merchant,
                category_tag=b.category_tag,
            )
        case "refund":
            return tx.refund(
                db,
                on=b.date,
                amount=b.amount,
                to_account_id=b.to_account_id,
                category_code=b.category_code,
                description=d or "Refund",
                merchant=b.merchant,
            )
        case "transfer":
            return tx.transfer(
                db,
                on=b.date,
                amount=b.amount,
                from_account_id=b.from_account_id,
                to_account_id=b.to_account_id,
                description=d or None,
            )
        case "ewallet_reload":
            return tx.ewallet_reload(
                db,
                on=b.date,
                amount=b.amount,
                ewallet_account_id=b.to_account_id,
                funding_account_id=b.from_account_id,
                fee=b.fee,
            )
        case "card_repayment":
            return tx.card_repayment(
                db,
                on=b.date,
                amount=b.amount,
                card_account_id=b.to_account_id,
                from_account_id=b.from_account_id,
                allocations=[a.model_dump() for a in b.allocations] if b.allocations else None,
            )
        case "shared_purchase":
            return tx.shared_purchase(
                db,
                on=b.date,
                total=b.amount,
                paid_from_account_id=b.from_account_id,
                category_code=b.category_code,
                my_share=b.my_share or ZERO,
                others=[o.model_dump() for o in b.others or []],
                merchant=b.merchant,
                description=d or None,
            )
        case "reimbursement_received":
            return tx.reimbursement_received(
                db,
                on=b.date,
                amount=b.amount,
                to_account_id=b.to_account_id,
                counterparty_id=b.counterparty_id,
                settles=[s.model_dump() for s in b.settles] if b.settles else None,
            )
        case "money_received_unknown":
            f, ev, j = funds.receive_unknown(
                db, on=b.date, amount=b.amount, to_account_id=b.to_account_id, from_name=b.from_name, note=b.description
            )
            return ev, j
        case "income_other":
            return tx.income_other(
                db,
                on=b.date,
                amount=b.amount,
                to_account_id=b.to_account_id,
                income_code=b.income_code or "4290",
                description=d or "Income",
            )
        case "loan_repayment":
            return loans.loan_payment(
                db,
                on=b.date,
                amount=b.amount,
                loan_account_id=b.to_account_id,
                from_account_id=b.from_account_id,
                split=b.split.model_dump(exclude_none=True) if b.split else None,
            )
        case "opening_balance":
            fa = accounts.get_account(db, b.account_id)
            return accounts.post_opening_balance(db, fa, b.amount, b.date)


def event_out(db: Session, ev: TransactionEvent, detail: bool = False) -> dict:
    links = db.execute(select(EventJournalLink).where(EventJournalLink.event_id == ev.id)).scalars().all()
    reversed_ = any(lk.role == "reversal" for lk in links)
    pj = next((lk.journal_id for lk in links if lk.role == "primary"), None)
    out = {
        "id": str(ev.id),
        "kind": ev.kind,
        "date": ev.effective_date.isoformat(),
        "description": ev.description,
        "amount": ev.gross_amount,
        "reversed": reversed_,
        "payment_account_id": str(ev.payment_account_id) if ev.payment_account_id else None,
        "category_code": (ev.payload or {}).get("category_code"),
        "effects": effects(db, pj) if pj else {},
    }
    if detail:
        out["journals"] = [
            {
                "journal_id": str(lk.journal_id),
                "role": lk.role,
                "kind": db.get(Journal, lk.journal_id).kind,
                "lines": ledger.journal_lines(db, lk.journal_id),
            }
            for lk in links
        ]
        out["portions"] = [
            {
                "id": str(p.id),
                "portion": p.portion,
                "amount": p.amount,
                "counterparty_id": str(p.counterparty_id) if p.counterparty_id else None,
                "outstanding": tx.portion_outstanding(db, p) if p.portion == "reimbursable" else None,
            }
            for p in db.scalars(select(EventPortion).where(EventPortion.event_id == ev.id))
        ]
        out["payload"] = ev.payload
    return out


def effects(db: Session, journal_id) -> dict:
    """Plain-language effect summary for a journal (the 'effect preview' in the UI)."""
    spending = ZERO
    changes: dict[str, str] = {}
    for p, a in db.execute(select(Posting, LedgerAccount).join(LedgerAccount).where(Posting.journal_id == journal_id)):
        if a.report_group == "spending":
            spending += p.amount
        fa = db.scalar(select(FinancialAccount).where(FinancialAccount.ledger_account_id == a.id))
        if fa and p.line_role != "fund_movement":
            sign = -1 if accounts.is_liability(fa) else 1
            key = f"{fa.nickname} {'owed' if sign < 0 else 'balance'}"
            changes[key] = str((p.amount * sign).quantize(ZERO) if True else 0)
    return {"your_spending": spending, "accounts": changes}


def _idempotent(db: Session, key: str | None, body: dict, fn):
    if not key:
        return fn()
    try:
        k = uuid.UUID(key)
    except ValueError:
        raise Unprocessable("idempotency_key_invalid", "Idempotency-Key must be a UUID.") from None
    h = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": str(k)})  # same key: one at a time
    rec = db.get(IdempotencyRecord, k)
    if rec:
        if rec.request_hash != h:
            raise Conflict("idempotency_key_reused", "This request key was already used for a different request.")
        return JSONResponse(rec.response, status_code=rec.status_code)
    out = _enc(fn())
    db.add(IdempotencyRecord(key=k, request_hash=h, response=out, status_code=201))
    return JSONResponse(out, status_code=201)


@router.post("/transactions", status_code=201)
def create_transaction(body: TxIn, db: DB, idempotency_key: Annotated[str | None, Header()] = None):
    def run():
        ev, j = _dispatch(db, body)
        return event_out(db, ev, detail=True)

    return _idempotent(db, idempotency_key, body.model_dump(mode="json"), run)


@router.get("/transactions")
def list_transactions(
    db: DB,
    start: dt.date | None = None,
    end: dt.date | None = None,
    account_id: uuid.UUID | None = None,
    kind: str | None = None,
    q: str | None = None,
    limit: int = Query(100, le=500),
):
    qq = select(TransactionEvent).order_by(TransactionEvent.effective_date.desc(), TransactionEvent.created_at.desc())
    if start:
        qq = qq.where(TransactionEvent.effective_date >= start)
    if end:
        qq = qq.where(TransactionEvent.effective_date <= end)
    if kind:
        qq = qq.where(TransactionEvent.kind == kind)
    if q:
        qq = qq.where(TransactionEvent.description.ilike(f"%{q}%"))
    if account_id:
        fa = accounts.get_account(db, account_id)
        sub = select(Posting.event_id).where(Posting.ledger_account_id == fa.ledger_account_id)
        qq = qq.where(TransactionEvent.id.in_(sub))
    return [event_out(db, ev) for ev in db.scalars(qq.limit(limit))]


@router.get("/transactions/{event_id}")
def get_transaction(event_id: uuid.UUID, db: DB):
    return event_out(db, tx.get_event(db, event_id), detail=True)


class ReasonIn(In):
    reason: str = Field(min_length=3)
    date: dt.date | None = None


@router.post("/transactions/{event_id}/reverse")
def reverse_transaction(event_id: uuid.UUID, body: ReasonIn, db: DB):
    ev = tx.get_event(db, event_id)
    tx.reverse_event(db, event_id, body.reason, body.date or today())
    if ev.kind == "card_repayment" and ev.payment_account_id:
        pj = tx.primary_journal(db, event_id)
        for p in db.scalars(select(Posting).where(Posting.journal_id == pj.id, Posting.amount > 0)):
            fa = db.scalar(select(FinancialAccount).where(FinancialAccount.ledger_account_id == p.ledger_account_id))
            if fa and fa.kind == "credit_card":
                cards.reallocate(db, fa)
    return event_out(db, ev, detail=True)


class RecatIn(In):
    category_code: str
    date: dt.date | None = None


@router.post("/transactions/{event_id}/recategorise")
def recategorise(event_id: uuid.UUID, body: RecatIn, db: DB):
    tx.recategorise(db, event_id, body.category_code, body.date or today())
    return event_out(db, tx.get_event(db, event_id), detail=True)


@router.post("/transactions/{event_id}/confirm")
def confirm(event_id: uuid.UUID, db: DB):
    return {"cash_lines_confirmed": tx.confirm(db, event_id)}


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


# ====================================================================== reimbursements
@router.get("/reimbursements")
def list_reimbursements(db: DB):
    people = reports.people_owing(db)
    return {"people": people, "totals": reports.reimbursements(db)}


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


# ====================================================================== cards
@router.get("/cards")
def list_cards(db: DB):
    return [
        cards.card_view(db, fa, today())
        for fa in db.scalars(
            select(FinancialAccount).where(FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False))
        )
    ]


@router.get("/cards/{card_id}")
def get_card(card_id: uuid.UUID, db: DB):
    return cards.card_view(db, accounts.get_account(db, card_id), today())


class CycleIn(In):
    statement_date: dt.date
    due_date: dt.date
    statement_balance: Money
    minimum_due: Money
    previous_balance: Money | None = None


@router.post("/cards/{card_id}/cycles", status_code=201)
def create_cycle(card_id: uuid.UUID, body: CycleIn, db: DB):
    c = cards.create_cycle(db, card_id, **body.model_dump())
    return cards.cycle_status(db, c, today())


class CyclePatch(In):
    statement_date: dt.date | None = None
    due_date: dt.date | None = None
    statement_balance: Money | None = None
    minimum_due: Money | None = None
    previous_balance: Money | None = None
    verified: bool | None = None
    reason: str | None = None


def _cycle_of(db: Session, card_id: uuid.UUID, cycle_id: uuid.UUID):
    """The statement must belong to the card in the URL (code review CR-F19)."""
    from finsight.cards.models import CardCycle

    c = db.get(CardCycle, cycle_id)
    if c is None or c.card_account_id != card_id:
        raise NotFound("cycle_not_found", "That statement doesn't exist for this card.")
    return c


@router.patch("/cards/{card_id}/cycles/{cycle_id}")
def patch_cycle(card_id: uuid.UUID, cycle_id: uuid.UUID, body: CyclePatch, db: DB):
    _cycle_of(db, card_id, cycle_id)
    changes = body.model_dump(exclude={"reason"})
    c = cards.update_cycle(db, cycle_id, changes, body.reason)
    return cards.cycle_status(db, c, today())


@router.put("/cards/{card_id}/cycles/{cycle_id}/components")
def put_components(card_id: uuid.UUID, cycle_id: uuid.UUID, body: dict[str, Money], db: DB):
    c = _cycle_of(db, card_id, cycle_id)
    cards.set_components(db, cycle_id, body)
    return cards.cycle_status(db, c, today())


class IssuerIn(In):
    amount: Money
    as_of: dt.date


@router.post("/cards/{card_id}/issuer-outstanding", status_code=201)
def issuer_outstanding(card_id: uuid.UUID, body: IssuerIn, db: DB):
    accounts.add_reported_figure(
        db, kind="current_outstanding", amount=body.amount, as_of=body.as_of, account_id=card_id
    )
    return cards.card_view(db, accounts.get_account(db, card_id), today())


class PlannedIn(In):
    amount: Money
    planned_date: dt.date
    from_account_id: uuid.UUID | None = None


@router.post("/cards/{card_id}/cycles/{cycle_id}/planned-payments", status_code=201)
def add_planned(card_id: uuid.UUID, cycle_id: uuid.UUID, body: PlannedIn, db: DB):
    _cycle_of(db, card_id, cycle_id)
    cards.add_planned(db, cycle_id, **body.model_dump())
    return cards.card_view(db, accounts.get_account(db, card_id), today())


@router.delete("/cards/{card_id}/planned-payments/{planned_id}")
def delete_planned(card_id: uuid.UUID, planned_id: uuid.UUID, db: DB):
    cards.cancel_planned(db, planned_id)
    return cards.card_view(db, accounts.get_account(db, card_id), today())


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


# ====================================================================== commitments
class CommitmentIn(In):
    kind: str
    label: str
    settlement_path: str
    cadence: str
    start_date: dt.date
    provider: str | None = None
    funding_account_id: uuid.UUID | None = None
    financing_account_id: uuid.UUID | None = None
    due_day: int | None = Field(None, ge=1, le=31)
    amount_kind: Literal["fixed", "variable", "schedule"] = "fixed"
    expected_amount: Money | None = None
    amount_min: Money | None = None
    amount_max: Money | None = None
    end_date: dt.date | None = None
    total_payments: int | None = Field(None, ge=1)
    category_code: str | None = None


@router.get("/commitments")
def list_commitments(db: DB):
    return commitments.summary(db, today())


@router.post("/commitments", status_code=201)
def create_commitment(body: CommitmentIn, db: DB):
    c = commitments.create(db, **body.model_dump())
    return commitments.view(db, c, today())


class CommitmentPatch(In):
    effective_from: dt.date | None = None
    label: str | None = None
    status: Literal["active", "paused", "completed", "cancelled"] | None = None
    end_date: dt.date | None = None
    cadence: str | None = None
    due_day: int | None = None
    expected_amount: Money | None = None
    amount_min: Money | None = None
    amount_max: Money | None = None


@router.patch("/commitments/{cid}")
def patch_commitment(cid: uuid.UUID, body: CommitmentPatch, db: DB):
    c = commitments.update(
        db, cid, effective_from=body.effective_from or today(), changes=body.model_dump(exclude={"effective_from"})
    )
    return commitments.view(db, c, today())


@router.get("/commitments/upcoming")
def upcoming(db: DB, days: int = Query(30, le=365)):
    return commitments.upcoming(db, today(), days)


@router.get("/commitments/{cid}")
def get_commitment(cid: uuid.UUID, db: DB):
    c = commitments.get(db, cid)
    return {**commitments.view(db, c, today()), "occurrences": commitments.occurrences(db, cid)}


class LinkIn(In):
    posting_id: uuid.UUID | None = None
    event_id: uuid.UUID | None = None
    amount: Money
    link_kind: Literal["charge", "payment", "fee", "refund", "early_settlement"] = "payment"


@router.post("/commitments/occurrences/{oid}/links", status_code=201)
def link_payment(oid: uuid.UUID, body: LinkIn, db: DB):
    pid = body.posting_id
    if pid is None and body.event_id:
        pj = tx.primary_journal(db, body.event_id)
        p = db.scalar(select(Posting).where(Posting.journal_id == pj.id, Posting.amount < 0).limit(1))
        if p is None:
            raise NotFound("posting_not_found", "Couldn't find the payment line.")
        pid = p.id
    commitments.link_payment(db, oid, posting_id=pid, amount=body.amount, link_kind=body.link_kind)
    from finsight.commitments.models import CommitmentOccurrence

    o = db.get(CommitmentOccurrence, oid)
    return {"occurrences": commitments.occurrences(db, o.commitment_id)}


@router.delete("/commitments/links/{link_id}")
def unlink_payment(link_id: uuid.UUID, db: DB):
    commitments.unlink(db, link_id)
    return {"ok": True}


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


__all__ = ["router", "Commitment"]
