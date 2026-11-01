import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import (
    LIQUID_KINDS,
    Counterparty,
    CreditCardProfile,
    FinancialAccount,
    Institution,
    ReportedFigure,
)
from finsight.core.clock import today
from finsight.core.errors import NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.ledger.chart import LEAF_PARENT, LOAN_PARENTS
from finsight.ledger.models import LedgerAccount

INSTITUTIONS = [  # FR-ONB-04
    ("maybank", "Maybank", "bank", True),
    ("cimb", "CIMB", "bank", True),
    ("public_bank", "Public Bank", "bank", True),
    ("rhb", "RHB", "bank", True),
    ("hong_leong", "Hong Leong Bank", "bank", True),
    ("ambank", "AmBank", "bank", True),
    ("uob", "UOB", "bank", False),
    ("alliance", "Alliance Bank", "bank", True),
    ("bank_islam", "Bank Islam", "bank", True),
    ("bsn", "BSN", "bank", True),
    ("ocbc", "OCBC", "bank", True),
    ("hsbc", "HSBC", "bank", True),
    ("affin", "Affin Bank", "bank", True),
    ("bank_rakyat", "Bank Rakyat", "bank", True),
    ("tng", "Touch 'n Go eWallet", "ewallet", False),
    ("shopeepay", "ShopeePay", "ewallet", False),
    ("grabpay", "GrabPay", "ewallet", False),
    ("boost", "Boost", "ewallet", False),
    ("mae", "MAE", "ewallet", False),
    ("spaylater", "Shopee SPayLater", "bnpl", False),
    ("tiktok_paylater", "TikTok PayLater", "bnpl", False),
    ("atome", "Atome", "bnpl", False),
    ("grab_paylater", "Grab PayLater", "bnpl", False),
    ("sloan", "Shopee SLoan", "lender", False),
    ("ptptn", "PTPTN", "lender", False),
    ("asnb", "ASNB", "other", False),
    ("kwsp", "KWSP / EPF", "other", False),
]


def seed_institutions(db: Session) -> int:
    have = {c for (c,) in db.execute(select(Institution.code))}
    n = 0
    for code, name, kind, isl in INSTITUTIONS:
        if code not in have:
            db.add(Institution(code=code, name=name, kind=kind, is_islamic_capable=isl))
            n += 1
    db.flush()
    return n


def get_account(db: Session, account_id: uuid.UUID) -> FinancialAccount:
    fa = db.get(FinancialAccount, account_id)
    if fa is None:
        raise NotFound("account_not_found", "That account doesn't exist.")
    return fa


def create_account(
    db: Session,
    *,
    kind: str,
    nickname: str,
    institution_id: uuid.UUID | None = None,
    masked_number: str | None = None,
    loan_type: str | None = None,
    is_islamic: bool = False,
    opening_balance: Decimal | None = None,
    opening_date: date | None = None,
    card: dict | None = None,
) -> FinancialAccount:
    """Creates the real-world account, its own ledger leaf (and accrued leaf for loans), and an opening journal."""
    if masked_number and (not masked_number.isdigit() or len(masked_number) > 4):
        raise Unprocessable("masked_number_invalid", "Only the last 4 digits may be stored.")
    if kind == "loan":
        if loan_type not in LOAN_PARENTS:
            raise Unprocessable("loan_type_required", "Choose what kind of loan this is.")
        p_parent, a_parent = LOAN_PARENTS[loan_type]
        leaf = ledger.create_leaf(db, p_parent, nickname)
        accrued = ledger.create_leaf(db, a_parent, f"{nickname} — interest/profit due")
    elif kind in LEAF_PARENT:
        leaf = ledger.create_leaf(db, LEAF_PARENT[kind], nickname)
        accrued = None
    else:
        raise Unprocessable("account_kind_invalid", "Unsupported account type.")
    fa = FinancialAccount(
        kind=kind,
        institution_id=institution_id,
        nickname=nickname,
        masked_number=masked_number,
        ledger_account_id=leaf.id,
        accrued_account_id=accrued.id if accrued else None,
        loan_type=loan_type,
        is_islamic=is_islamic,
        is_liquid=kind in LIQUID_KINDS,
        opened_on=opening_date,
    )
    db.add(fa)
    db.flush()
    if kind == "credit_card":
        card = card or {}
        db.add(
            CreditCardProfile(
                financial_account_id=fa.id,
                credit_limit=card.get("credit_limit"),
                statement_day=card.get("statement_day"),
                due_day=card.get("due_day"),
            )
        )
    if opening_balance:
        post_opening_balance(db, fa, opening_balance, opening_date or today())
    db.flush()
    return fa


def is_liability(fa: FinancialAccount) -> bool:
    return fa.kind in {"credit_card", "loan", "bnpl"}


def post_opening_balance(db: Session, fa: FinancialAccount, amount: Decimal, on: date):
    """T15. For liabilities `amount` is what is owed (positive)."""
    from finsight.transactions.service import record_event

    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Opening balance must be positive (for debts: amount owed).")
    sign = -1 if is_liability(fa) else 1
    lines = [
        ledger.Line(fa.ledger_account_id, sign * amount, "opening"),
        ledger.Line("3100", -sign * amount, "opening"),
    ]
    return record_event(
        db,
        kind="opening_balance",
        on=on,
        description=f"Opening balance — {fa.nickname}",
        gross=amount,
        payment_account_id=fa.id,
        lines=lines,
    )


def account_balance(db: Session, fa: FinancialAccount, as_of: date | None = None) -> Decimal:
    b = ledger.balance(db, fa.ledger_account_id, as_of)
    return -b if is_liability(fa) else b


def get_or_create_counterparty(db: Session, name: str, kind: str = "person") -> Counterparty:
    name = name.strip()
    cp = db.scalar(select(Counterparty).where(Counterparty.name.ilike(name), Counterparty.kind == kind))
    if cp is None:
        cp = Counterparty(name=name, kind=kind)
        db.add(cp)
        db.flush()
    return cp


def add_reported_figure(
    db: Session,
    *,
    kind: str,
    amount: Decimal,
    as_of: date,
    account_id: uuid.UUID | None,
    subject: str = "account",
    note: str | None = None,
    source: str = "manual",
    document_id: uuid.UUID | None = None,
) -> ReportedFigure:
    rf = ReportedFigure(
        financial_account_id=account_id,
        subject=subject,
        kind=kind,
        amount=amount,
        as_of=as_of,
        note=note,
        source=source,
        document_id=document_id,
    )
    db.add(rf)
    db.flush()
    return rf


def latest_reported(db: Session, account_id: uuid.UUID | None, kind: str, subject: str = "account"):
    q = select(ReportedFigure).where(ReportedFigure.kind == kind, ReportedFigure.subject == subject)
    q = q.where(ReportedFigure.financial_account_id == account_id) if account_id else q
    return db.scalar(q.order_by(ReportedFigure.as_of.desc(), ReportedFigure.created_at.desc()).limit(1))


def ledger_leaf(db: Session, account_id: uuid.UUID) -> LedgerAccount:
    return db.get(LedgerAccount, get_account(db, account_id).ledger_account_id)
