"""HTTP routes: Transactions (events) and reimbursements."""

import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts import service as accounts
from finsight.accounts.models import FinancialAccount
from finsight.cards import service as cards
from finsight.core.clock import today
from finsight.core.http import DB, In, idempotent
from finsight.core.money import ZERO, Money
from finsight.funds import service as funds
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, LedgerAccount, Posting
from finsight.loans import service as loans
from finsight.reports import service as reports
from finsight.security.deps import protected
from finsight.transactions import service as tx
from finsight.transactions.models import EventJournalLink, EventPortion, TransactionEvent

router = APIRouter(dependencies=protected)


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
        "evidence": evidence_summary(db, [lk.journal_id for lk in links]),
    }
    if detail:
        out["sources"] = evidence_sources(db, [lk.journal_id for lk in links])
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


def _cash_postings(db: Session, journal_ids):
    from finsight.ledger.models import LedgerAccount

    return db.scalars(
        select(Posting)
        .join(LedgerAccount, LedgerAccount.id == Posting.ledger_account_id)
        .where(Posting.journal_id.in_(journal_ids), Posting.line_role == "cash_movement")
    ).all()


def evidence_summary(db: Session, journal_ids) -> str:
    """FR-DATA-03/04: 'statement' only when every cash/card line is backed by an imported statement row;
    'partial' when some are; otherwise 'unverified' (entered by hand, not yet seen on a statement)."""
    if not journal_ids:
        return "unverified"
    ps = _cash_postings(db, journal_ids)
    if not ps:
        return "non_cash"
    status = [ledger.evidence_status(db, p.id) == "statement_reconciled" for p in ps]
    return "statement" if all(status) else "partial" if any(status) else "unverified"


def evidence_sources(db: Session, journal_ids) -> list[dict]:
    """FR-UI-08: every statement row backing this transaction: document, page, row, printed text."""
    from finsight.imports.models import Document, Statement, StatementLine, StatementLineLink

    out = []
    ps = _cash_postings(db, journal_ids)
    if not ps:
        return out
    rows = db.execute(
        select(StatementLineLink, StatementLine, Statement)
        .join(StatementLine, StatementLine.id == StatementLineLink.statement_line_id)
        .join(Statement, Statement.id == StatementLine.statement_id)
        .where(StatementLineLink.posting_id.in_([p.id for p in ps]))
        .order_by(Statement.period_end, StatementLine.line_no)
    ).all()
    for lk, ln, st in rows:
        doc = db.get(Document, st.document_id) if st.document_id else None
        out.append(
            {
                "statement_id": str(st.id),
                "document_id": str(st.document_id) if st.document_id else None,
                "document_name": doc.original_name if doc else None,
                "page": ln.page,
                "line_no": ln.line_no,
                "printed": ln.raw_text,
                "card": ln.card,  # which card on a multi-card statement (name + last 4)
                "link_kind": lk.link_kind,
                "period_end": st.period_end.isoformat() if st.period_end else None,
                "reconciliation_status": st.reconciliation_status,
            }
        )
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


@router.post("/transactions", status_code=201)
def create_transaction(body: TxIn, db: DB, idempotency_key: Annotated[str | None, Header()] = None):
    def run():
        ev, j = _dispatch(db, body)
        return event_out(db, ev, detail=True)

    return idempotent(db, idempotency_key, body.model_dump(mode="json"), run)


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


# ====================================================================== reimbursements
@router.get("/reimbursements")
def list_reimbursements(db: DB):
    people = reports.people_owing(db)
    return {"people": people, "totals": reports.reimbursements(db)}
