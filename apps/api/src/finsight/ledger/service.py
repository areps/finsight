"""The ONLY writer of journals and postings (ADR-0001/0002).

Every other module builds a JournalDraft and calls post_journal(). Validation here mirrors the
database triggers so errors are friendly; the database remains the last line of defence.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.ledger.chart import CHART
from finsight.ledger.models import Fund, Journal, LedgerAccount, Posting, PostingEvidence

# Journals of these kinds may never move cash (INV-09a).
CLASSIFICATION_KINDS = {
    "classify_unresolved",
    "reclassification",
    "fund_movement",
    "loan_allocation",
    "loan_accrual",
    "salary_breakdown",
    "salary_breakdown_revision",
    "epf_reconciliation",
    "recategorise",
}


@dataclass
class Line:
    account: uuid.UUID | str  # ledger_account id or code
    amount: Decimal
    role: str = "cash_movement"
    fund_id: uuid.UUID | None = None
    counterparty_id: uuid.UUID | None = None
    ref_account_id: uuid.UUID | None = None
    category_tag: str | None = None
    memo: str | None = None


@dataclass
class JournalDraft:
    effective_date: date
    kind: str
    lines: list[Line]
    memo: str | None = None
    reverses_journal_id: uuid.UUID | None = None
    corrects_journal_id: uuid.UUID | None = None
    correction_group_id: uuid.UUID | None = None
    source: str = "manual"
    allow_reconciled_reversal: bool = False  # only the controlled correction workflow sets this
    extra: dict = field(default_factory=dict)


# ------------------------------------------------------------------ chart helpers
def seed_chart(db: Session) -> int:
    existing = {c for (c,) in db.execute(select(LedgerAccount.code))}
    by_code = {a.code: a for a in db.scalars(select(LedgerAccount))}
    n = 0
    for code, name, cls, parent, leaf, liquid, grp in CHART:
        if code in existing:
            continue
        acc = LedgerAccount(
            code=code,
            name=name,
            cls=cls,
            parent_id=by_code[parent].id if parent else None,
            is_leaf=leaf,
            is_liquid=liquid,
            is_system=True,
            report_group=grp,
        )
        db.add(acc)
        db.flush()
        by_code[code] = acc
        n += 1
    return n


def account_by_code(db: Session, code: str) -> LedgerAccount:
    acc = db.scalar(select(LedgerAccount).where(LedgerAccount.code == code))
    if acc is None:
        raise NotFound("account_not_found", f"Ledger account {code} does not exist.")
    return acc


def create_leaf(db: Session, parent_code: str, name: str) -> LedgerAccount:
    parent = account_by_code(db, parent_code)
    n = db.scalar(select(func.count()).select_from(LedgerAccount).where(LedgerAccount.parent_id == parent.id)) or 0
    leaf = LedgerAccount(
        code=f"{parent_code}-{n + 1:02d}",
        name=name,
        cls=parent.cls,
        parent_id=parent.id,
        is_leaf=True,
        is_liquid=parent.is_liquid,
        is_system=False,
        report_group=parent.report_group,
    )
    db.add(leaf)
    db.flush()
    return leaf


def _resolve(db: Session, ref: uuid.UUID | str, cache: dict) -> LedgerAccount:
    if ref in cache:
        return cache[ref]
    acc = account_by_code(db, ref) if isinstance(ref, str) else db.get(LedgerAccount, ref)
    if acc is None:
        raise NotFound("account_not_found", "Ledger account does not exist.")
    cache[ref] = acc
    return acc


# ------------------------------------------------------------------ posting
_source: ContextVar[str | None] = ContextVar("finsight_journal_source", default=None)


@contextmanager
def posting_source(source: str) -> Iterator[None]:
    """Journals posted inside this block record `source` (e.g. 'import' when a statement line is accepted)."""
    token = _source.set(source)
    try:
        yield
    finally:
        _source.reset(token)


def post_journal(db: Session, draft: JournalDraft, event_id: uuid.UUID | None = None) -> Journal:
    if len(draft.lines) < 2:
        raise Unprocessable("journal_unbalanced", "A journal needs at least two lines.")
    total = sum((ln.amount for ln in draft.lines), ZERO)
    if total != ZERO:
        raise Unprocessable("journal_unbalanced", f"Journal lines sum to {total}, expected 0.00.")
    cache: dict = {}
    accounts = [_resolve(db, ln.account, cache) for ln in draft.lines]
    funds: dict[uuid.UUID, Fund] = {}
    for ln, acc in zip(draft.lines, accounts, strict=True):
        if ln.amount == ZERO:
            raise Unprocessable("zero_line", "Journal lines cannot be zero.")
        if not acc.is_leaf or acc.archived:
            raise Unprocessable("account_not_postable", f"Account {acc.code} cannot receive postings.")
        if ln.fund_id:
            f = funds.get(ln.fund_id) or db.get(Fund, ln.fund_id)
            if f is None:
                raise NotFound("fund_not_found", "Fund does not exist.")
            funds[f.id] = f
            if not (acc.is_liquid or acc.id == f.offset_account_id):  # F1
                raise Unprocessable("fund_not_allowed", f"Money set aside cannot be tagged on {acc.code}.")
        if acc.code == "9200" and ln.ref_account_id is None:
            raise Unprocessable("loan_reference_required", "Payments awaiting allocation need a loan.")
        if draft.kind in CLASSIFICATION_KINDS and (
            ln.role == "cash_movement" or (acc.is_liquid and ln.role != "fund_movement")
        ):  # INV-09a: classification only relabels money in place
            raise Unprocessable(
                "cash_line_in_classification", "Classifications and corrections of this kind cannot move cash."
            )
    fm: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)  # F4
    for ln, acc in zip(draft.lines, accounts, strict=True):
        if ln.role == "fund_movement":
            fm[acc.id] += ln.amount
    if any(v != ZERO for v in fm.values()):
        raise Unprocessable("fund_movement_unbalanced", "Relabelling money must net to zero per account.")

    if draft.reverses_journal_id:
        _check_reversal(db, draft)

    j = Journal(
        effective_date=draft.effective_date,
        kind=draft.kind,
        memo=draft.memo,
        reverses_journal_id=draft.reverses_journal_id,
        corrects_journal_id=draft.corrects_journal_id,
        correction_group_id=draft.correction_group_id,
        source=_source.get() if draft.source == "manual" and _source.get() else draft.source,
    )
    db.add(j)
    db.flush()
    new_cash: list[Posting] = []
    for ln, acc in zip(draft.lines, accounts, strict=True):
        p = Posting(
            journal_id=j.id,
            ledger_account_id=acc.id,
            amount=ln.amount,
            fund_id=ln.fund_id,
            line_role=ln.role,
            counterparty_id=ln.counterparty_id,
            ref_account_id=ln.ref_account_id,
            category_tag=ln.category_tag,
            memo=ln.memo,
            event_id=event_id,
        )
        db.add(p)
        if ln.role == "cash_movement" and acc.is_liquid:
            new_cash.append(p)
    db.flush()
    for p in new_cash:
        db.add(PostingEvidence(posting_id=p.id, status="unverified_manual"))
    for f in funds.values():  # F2 / F3
        check_fund(db, f)
    db.flush()
    return j


def _check_reversal(db: Session, draft: JournalDraft) -> None:
    orig = db.get(Journal, draft.reverses_journal_id)
    if orig is None:
        raise NotFound("journal_not_found", "Journal to reverse does not exist.")
    if db.scalar(select(Journal.id).where(Journal.reverses_journal_id == orig.id)):
        raise Conflict("already_reversed", "This entry has already been reversed.")
    if not draft.allow_reconciled_reversal:
        for p in db.scalars(select(Posting).where(Posting.journal_id == orig.id)):
            if evidence_status(db, p.id) == "statement_reconciled":  # INV-09b
                raise Conflict(
                    "reconciled_cash",
                    "This transaction is matched to a bank statement. Use the statement correction workflow instead.",
                )


def reverse_journal(
    db: Session,
    journal_id: uuid.UUID,
    reason: str,
    effective_date: date,
    allow_reconciled_reversal: bool = False,
    correction_group_id: uuid.UUID | None = None,
) -> Journal:
    """INV-09c: full mirror journal, once only, reason recorded."""
    if not reason or not reason.strip():
        raise Unprocessable("reason_required", "Please give a reason for reversing this entry.")
    if db.get(Journal, journal_id) is None:
        raise NotFound("journal_not_found", "Journal to reverse does not exist.")
    lines = [
        Line(
            p.ledger_account_id,
            -p.amount,
            p.line_role,
            p.fund_id,
            p.counterparty_id,
            p.ref_account_id,
            p.category_tag,
            p.memo,
        )
        for p in db.scalars(select(Posting).where(Posting.journal_id == journal_id).order_by(Posting.id))
    ]
    return post_journal(
        db,
        JournalDraft(
            effective_date,
            "reversal",
            lines,
            memo=reason,
            reverses_journal_id=journal_id,
            correction_group_id=correction_group_id,
            allow_reconciled_reversal=allow_reconciled_reversal,
        ),
    )


def reversed_journals():
    """Subquery of journal ids that have been reversed."""
    return select(Journal.reverses_journal_id).where(Journal.reverses_journal_id.is_not(None))


def is_reversed(db: Session, journal_id: uuid.UUID) -> bool:
    return db.scalar(select(Journal.id).where(Journal.reverses_journal_id == journal_id).limit(1)) is not None


def evidence_status(db: Session, posting_id: uuid.UUID) -> str | None:
    return db.scalar(
        select(PostingEvidence.status)
        .where(PostingEvidence.posting_id == posting_id)
        .order_by(PostingEvidence.recorded_at.desc(), PostingEvidence.id.desc())
        .limit(1)
    )


def add_evidence(
    db: Session,
    posting_id: uuid.UUID,
    status: str,
    *,
    statement_line_id: uuid.UUID | None = None,
    reason: str | None = None,
) -> None:
    """Append-only (INV-08): evidence is added, never edited."""
    db.add(PostingEvidence(posting_id=posting_id, status=status, statement_line_id=statement_line_id, reason=reason))


def set_evidence(db: Session, journal_id: uuid.UUID, status: str, reason: str | None = None) -> int:
    n = 0
    for p in db.scalars(select(Posting).where(Posting.journal_id == journal_id, Posting.line_role == "cash_movement")):
        db.add(PostingEvidence(posting_id=p.id, status=status, reason=reason))
        n += 1
    return n


# ------------------------------------------------------------------ fund rules
def fund_cash(db: Session, fund_id: uuid.UUID) -> Decimal:
    return (
        db.scalar(
            select(func.coalesce(func.sum(Posting.amount), 0))
            .join(LedgerAccount)
            .where(Posting.fund_id == fund_id, LedgerAccount.is_liquid.is_(True))
        )
        or ZERO
    )


def fund_offset(db: Session, f: Fund) -> Decimal:
    if not f.offset_account_id:
        return ZERO
    return (
        db.scalar(
            select(func.coalesce(func.sum(Posting.amount), 0)).where(
                Posting.fund_id == f.id, Posting.ledger_account_id == f.offset_account_id
            )
        )
        or ZERO
    )


def check_fund(db: Session, f: Fund) -> None:
    db.flush()
    cash = Decimal(fund_cash(db, f.id))
    if cash < ZERO:  # F2
        raise Unprocessable("fund_overdrawn", f"Only RM{cash + 0:.2f} is left in “{f.label}”.")
    if f.offset_account_id is not None:  # F3
        off = Decimal(fund_offset(db, f))
        if cash != -off:
            raise Unprocessable(
                "fund_out_of_balance", f"Money set aside for “{f.label}” ({cash}) does not match what is owed ({-off})."
            )


# ------------------------------------------------------------------ balances
def balance(
    db: Session,
    account_id: uuid.UUID,
    as_of: date | None = None,
    fund_id: uuid.UUID | None = None,
    free_only: bool = False,
    counterparty_id: uuid.UUID | None = None,
    ref_account_id: uuid.UUID | None = None,
) -> Decimal:
    q = select(func.coalesce(func.sum(Posting.amount), 0)).join(Journal).where(Posting.ledger_account_id == account_id)
    if as_of:
        q = q.where(Journal.effective_date <= as_of)
    if fund_id:
        q = q.where(Posting.fund_id == fund_id)
    if free_only:
        q = q.where(Posting.fund_id.is_(None))
    if counterparty_id:
        q = q.where(Posting.counterparty_id == counterparty_id)
    if ref_account_id:
        q = q.where(Posting.ref_account_id == ref_account_id)
    return Decimal(db.scalar(q) or 0).quantize(Decimal("0.01"))


def balances_by_account(db: Session, as_of: date | None = None) -> dict[uuid.UUID, Decimal]:
    q = select(Posting.ledger_account_id, func.sum(Posting.amount)).join(Journal).group_by(Posting.ledger_account_id)
    if as_of:
        q = q.where(Journal.effective_date <= as_of)
    return {a: Decimal(v) for a, v in db.execute(q)}


def journal_lines(db: Session, journal_id: uuid.UUID) -> list[dict]:
    rows = db.execute(
        select(Posting, LedgerAccount).join(LedgerAccount).where(Posting.journal_id == journal_id).order_by(Posting.id)
    )
    return [
        {
            "posting_id": str(p.id),
            "account_code": a.code,
            "account": a.name,
            "amount": p.amount,
            "line_role": p.line_role,
            "fund_id": str(p.fund_id) if p.fund_id else None,
            "counterparty_id": str(p.counterparty_id) if p.counterparty_id else None,
        }
        for p, a in rows
    ]
