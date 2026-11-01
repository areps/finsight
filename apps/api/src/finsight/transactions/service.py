"""Everyday events → journals via posting templates (docs/accounting-model.md §4)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.accounts.models import Counterparty, FinancialAccount
from finsight.accounts.service import get_account, get_or_create_counterparty
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.ledger.chart import SPENDING_CATEGORIES
from finsight.ledger.models import Journal, Posting
from finsight.transactions.models import EventJournalLink, EventPortion, ReimbursementSettlement, TransactionEvent

INCOME_CODES = {"4210", "4220", "4290", "4310", "4320", "4400", "4190"}


def _positive(amount: Decimal, what: str = "Amount") -> None:
    if amount is None or amount <= ZERO:
        raise Unprocessable("amount_invalid", f"{what} must be more than RM0.00.")


def _category(code: str | None) -> str:
    code = code or "5599"
    if code not in SPENDING_CATEGORIES:
        raise Unprocessable("category_invalid", "Choose a spending category.")
    return code


def record_event(
    db: Session,
    *,
    kind: str,
    on: date,
    description: str,
    gross: Decimal,
    lines: list[ledger.Line],
    merchant_id: uuid.UUID | None = None,
    payment_account_id: uuid.UUID | None = None,
    payload: dict | None = None,
    journal_kind: str | None = None,
    memo: str | None = None,
    portions: list[EventPortion] | None = None,
) -> tuple[TransactionEvent, Journal]:
    ev = TransactionEvent(
        kind=kind,
        effective_date=on,
        description=description,
        gross_amount=gross,
        merchant_counterparty_id=merchant_id,
        payment_account_id=payment_account_id,
        payload=payload or {},
    )
    db.add(ev)
    db.flush()
    j = ledger.post_journal(db, ledger.JournalDraft(on, journal_kind or kind, lines, memo=memo), event_id=ev.id)
    db.add(EventJournalLink(event_id=ev.id, journal_id=j.id, role="primary"))
    for p in portions or []:
        p.event_id = ev.id
        db.add(p)
    db.flush()
    if portions:  # INV-11
        total = sum((p.amount for p in portions), ZERO)
        if total != gross:
            raise Unprocessable("portions_mismatch", f"Shares add up to {total}, but the total is {gross}.")
    return ev, j


def link(db: Session, event_id: uuid.UUID, journal_id: uuid.UUID, role: str) -> None:
    db.add(EventJournalLink(event_id=event_id, journal_id=journal_id, role=role))
    db.flush()


def get_event(db: Session, event_id: uuid.UUID) -> TransactionEvent:
    ev = db.get(TransactionEvent, event_id)
    if ev is None:
        raise NotFound("transaction_not_found", "That transaction doesn't exist.")
    return ev


def primary_journal(db: Session, event_id: uuid.UUID) -> Journal:
    jid = db.scalar(
        select(EventJournalLink.journal_id).where(
            EventJournalLink.event_id == event_id, EventJournalLink.role == "primary"
        )
    )
    return db.get(Journal, jid)


def _source_line(fa: FinancialAccount, amount: Decimal, fund_id=None) -> ledger.Line:
    """Money leaving a payment instrument (bank/eWallet/cash/card/BNPL)."""
    if fa.kind not in {"bank", "cash", "ewallet", "credit_card", "bnpl"}:
        raise Unprocessable("payment_account_invalid", "Pay from a bank, cash, eWallet, card or BNPL account.")
    if fund_id and not fa.is_liquid:
        raise Unprocessable("fund_not_allowed", "Money set aside lives in bank, cash or eWallet accounts.")
    return ledger.Line(fa.ledger_account_id, -amount, "cash_movement", fund_id=fund_id)


# ------------------------------------------------------------------ T01 spend
def spend(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    from_account_id: uuid.UUID,
    category_code: str | None,
    description: str,
    merchant: str | None = None,
    category_tag: str | None = None,
):
    _positive(amount)
    fa = get_account(db, from_account_id)
    cat = _category(category_code)
    m = get_or_create_counterparty(db, merchant, "merchant") if merchant else None
    lines = [
        ledger.Line(cat, amount, "accrual", category_tag=category_tag, counterparty_id=m.id if m else None),
        _source_line(fa, amount),
    ]
    portions = [EventPortion(portion="personal", category_code=cat, amount=amount)]
    return record_event(
        db,
        kind="spend",
        on=on,
        description=description,
        gross=amount,
        lines=lines,
        merchant_id=m.id if m else None,
        payment_account_id=fa.id,
        portions=portions,
        payload={"category_code": cat, "category_tag": category_tag},
    )


# ------------------------------------------------------------------ T02 refund
def refund(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    to_account_id: uuid.UUID,
    category_code: str | None,
    description: str,
    merchant: str | None = None,
):
    _positive(amount)
    fa = get_account(db, to_account_id)
    if fa.kind not in {"bank", "cash", "ewallet", "credit_card", "bnpl"}:
        raise Unprocessable(
            "payment_account_invalid", "Refunds go back to a bank, cash, eWallet, card or BNPL account."
        )
    cat = _category(category_code)
    lines = [ledger.Line(fa.ledger_account_id, amount, "cash_movement"), ledger.Line(cat, -amount, "accrual")]
    m = get_or_create_counterparty(db, merchant, "merchant") if merchant else None
    return record_event(
        db,
        kind="refund",
        on=on,
        description=description,
        gross=amount,
        lines=lines,
        merchant_id=m.id if m else None,
        payment_account_id=fa.id,
    )


# ------------------------------------------------------------------ T03 transfer
def transfer(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    from_account_id: uuid.UUID,
    to_account_id: uuid.UUID,
    description: str | None = None,
    fund_id: uuid.UUID | None = None,
):
    _positive(amount)
    src, dst = get_account(db, from_account_id), get_account(db, to_account_id)
    if src.id == dst.id:
        raise Unprocessable("same_account", "Pick two different accounts.")
    if not (src.is_liquid and dst.is_liquid):
        raise Unprocessable("transfer_accounts_invalid", "Transfers are between bank, cash or eWallet accounts.")
    lines = [
        ledger.Line(dst.ledger_account_id, amount, "cash_movement", fund_id=fund_id),
        ledger.Line(src.ledger_account_id, -amount, "cash_movement", fund_id=fund_id),
    ]
    return record_event(
        db,
        kind="transfer",
        on=on,
        description=description or f"{src.nickname} → {dst.nickname}",
        gross=amount,
        lines=lines,
        payment_account_id=src.id,
    )


# ------------------------------------------------------------------ T04 eWallet reload
def ewallet_reload(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    ewallet_account_id: uuid.UUID,
    funding_account_id: uuid.UUID,
    fee: Decimal | None = None,
):
    _positive(amount)
    ew, src = get_account(db, ewallet_account_id), get_account(db, funding_account_id)
    if ew.kind != "ewallet":
        raise Unprocessable("not_ewallet", "Choose the eWallet you topped up.")
    if src.kind not in {"credit_card", "bank", "cash"}:
        raise Unprocessable("funding_invalid", "Top up from a card or bank account.")
    lines = [
        ledger.Line(ew.ledger_account_id, amount, "cash_movement"),
        ledger.Line(src.ledger_account_id, -amount, "cash_movement"),
    ]
    if fee:
        _positive(fee, "Fee")
        lines += [
            ledger.Line("5920" if src.kind == "credit_card" else "5990", fee, "accrual"),
            ledger.Line(src.ledger_account_id, -fee, "cash_movement"),
        ]
    return record_event(
        db,
        kind="ewallet_reload",
        on=on,
        description=f"{ew.nickname} top-up from {src.nickname}",
        gross=amount,
        lines=lines,
        payment_account_id=src.id,
    )


# ------------------------------------------------------------------ T05 card repayment
def card_repayment(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    card_account_id: uuid.UUID,
    from_account_id: uuid.UUID,
    allocations: list[dict] | None = None,
):
    from finsight.cards.service import allocate_payment

    _positive(amount)
    card, src = get_account(db, card_account_id), get_account(db, from_account_id)
    if card.kind != "credit_card":
        raise Unprocessable("not_card", "Choose the credit card you paid.")
    if not src.is_liquid:
        raise Unprocessable("funding_invalid", "Pay the card from a bank, cash or eWallet account.")
    lines = [
        ledger.Line(card.ledger_account_id, amount, "cash_movement"),
        ledger.Line(src.ledger_account_id, -amount, "cash_movement"),
    ]
    ev, j = record_event(
        db,
        kind="card_repayment",
        on=on,
        description=f"{card.nickname} payment",
        gross=amount,
        lines=lines,
        payment_account_id=src.id,
    )
    card_posting = db.scalar(
        select(Posting).where(Posting.journal_id == j.id, Posting.ledger_account_id == card.ledger_account_id)
    )
    allocate_payment(db, card, card_posting, allocations)
    return ev, j


# ------------------------------------------------------------------ T06 shared purchase
def shared_purchase(
    db: Session,
    *,
    on: date,
    total: Decimal,
    paid_from_account_id: uuid.UUID,
    category_code: str | None,
    my_share: Decimal,
    others: list[dict],
    merchant: str | None,
    description: str | None = None,
):
    _positive(total, "Total")
    fa = get_account(db, paid_from_account_id)
    cat = _category(category_code)
    if my_share < ZERO:
        raise Unprocessable("amount_invalid", "Your share can't be negative.")
    m = get_or_create_counterparty(db, merchant, "merchant") if merchant else None
    lines: list[ledger.Line] = []
    portions: list[EventPortion] = []
    if my_share > ZERO:
        lines.append(ledger.Line(cat, my_share, "accrual", counterparty_id=m.id if m else None))
        portions.append(EventPortion(portion="personal", category_code=cat, amount=my_share))
    for o in others:
        _positive(o["amount"], "Each person's share")
        cp = get_or_create_counterparty(db, o["name"]) if o.get("name") else db.get(Counterparty, o["counterparty_id"])
        if cp is None:
            raise Unprocessable("person_invalid", "Say who shared the purchase.")
        lines.append(ledger.Line("1310", o["amount"], "accrual", counterparty_id=cp.id))
        portions.append(EventPortion(portion="reimbursable", counterparty_id=cp.id, amount=o["amount"]))
    lines.append(_source_line(fa, total))
    if sum((p.amount for p in portions), ZERO) != total:
        raise Unprocessable("portions_mismatch", "Your share plus everyone else's must equal the total.")
    return record_event(
        db,
        kind="shared_purchase",
        on=on,
        description=description or (merchant or "Shared purchase"),
        gross=total,
        lines=lines,
        merchant_id=m.id if m else None,
        payment_account_id=fa.id,
        portions=portions,
        payload={"category_code": cat},
    )


# ------------------------------------------------------------------ T07 reimbursement received
def settled_amount(db: Session, portion_id: uuid.UUID) -> Decimal:
    """Paybacks recorded against a portion, ignoring paybacks that were later reversed."""
    v = db.scalar(
        select(func.coalesce(func.sum(ReimbursementSettlement.amount), 0))
        .join(Posting, Posting.id == ReimbursementSettlement.posting_id)
        .where(
            ReimbursementSettlement.portion_id == portion_id,
            Posting.journal_id.not_in(ledger.reversed_journals()),
        )
    )
    return Decimal(v or 0).quantize(Decimal("0.01"))


def portion_outstanding(db: Session, portion: EventPortion) -> Decimal:
    return (portion.amount - settled_amount(db, portion.id)).quantize(Decimal("0.01"))


def is_event_reversed(db: Session, event_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(EventJournalLink.journal_id)
            .where(EventJournalLink.event_id == event_id, EventJournalLink.role == "reversal")
            .limit(1)
        )
        is not None
    )


def open_portions(db: Session, counterparty_id: uuid.UUID) -> list[EventPortion]:
    q = (
        select(EventPortion)
        .join(TransactionEvent)
        .where(EventPortion.counterparty_id == counterparty_id, EventPortion.portion == "reimbursable")
        .order_by(TransactionEvent.effective_date, EventPortion.id)
    )
    return [p for p in db.scalars(q) if not is_event_reversed(db, p.event_id) and portion_outstanding(db, p) > ZERO]


def reimbursement_received(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    to_account_id: uuid.UUID,
    counterparty_id: uuid.UUID,
    settles: list[dict] | None = None,
):
    _positive(amount)
    fa = get_account(db, to_account_id)
    if not fa.is_liquid:
        raise Unprocessable("account_invalid", "Paybacks arrive in a bank, cash or eWallet account.")
    db.get(Counterparty, counterparty_id, with_for_update=True)  # serialise paybacks per person
    plan: list[tuple[EventPortion, Decimal]] = []
    if settles:
        for s in settles:
            p = db.get(EventPortion, s["portion_id"])
            if p is None or p.counterparty_id != counterparty_id or is_event_reversed(db, p.event_id):
                raise Unprocessable("portion_invalid", "That share doesn't belong to this person.")
            if s["amount"] > portion_outstanding(db, p):
                raise Unprocessable("exceeds_outstanding", "That's more than they still owe for this purchase.")
            plan.append((p, s["amount"]))
    else:
        left = amount
        for p in open_portions(db, counterparty_id):
            take = min(left, portion_outstanding(db, p))
            plan.append((p, take))
            left -= take
            if left == ZERO:
                break
    owed = ledger.balance(db, ledger.account_by_code(db, "1310").id, counterparty_id=counterparty_id)
    if sum((a for _, a in plan), ZERO) != amount or amount > owed:
        raise Unprocessable("exceeds_outstanding", "That's more than this person still owes you.")
    lines = [
        ledger.Line(fa.ledger_account_id, amount, "cash_movement"),
        ledger.Line("1310", -amount, "accrual", counterparty_id=counterparty_id),
    ]
    ev, j = record_event(
        db,
        kind="reimbursement_received",
        on=on,
        description="Payback received",
        gross=amount,
        lines=lines,
        payment_account_id=fa.id,
        payload={"counterparty_id": str(counterparty_id)},
    )
    receivable_line = db.scalar(select(Posting).where(Posting.journal_id == j.id, Posting.amount < 0))
    for p, a in plan:
        db.add(ReimbursementSettlement(portion_id=p.id, posting_id=receivable_line.id, amount=a))
        link(db, p.event_id, j.id, "settlement")
    db.flush()
    from finsight.cards.credit_float import apply_reimbursement_rule

    apply_reimbursement_rule(db, ev, plan)  # FR-SHARE-07: default off; never reserves unless the owner turned it on
    return ev, j


# ------------------------------------------------------------------ other income
def income_other(
    db: Session, *, on: date, amount: Decimal, to_account_id: uuid.UUID, income_code: str, description: str
):
    _positive(amount)
    if income_code not in INCOME_CODES:
        raise Unprocessable("income_code_invalid", "Choose an income type.")
    fa = get_account(db, to_account_id)
    if not fa.is_liquid:
        raise Unprocessable("account_invalid", "Income arrives in a bank, cash or eWallet account.")
    lines = [ledger.Line(fa.ledger_account_id, amount, "cash_movement"), ledger.Line(income_code, -amount, "accrual")]
    return record_event(
        db, kind="income_other", on=on, description=description, gross=amount, lines=lines, payment_account_id=fa.id
    )


FINANCING_COST_CODES = ("5910", "5920", "5930", "5940", "5950", "5960", "5990")


def charge(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    account_id: uuid.UUID,
    account_code: str,
    description: str,
    reversal: bool = False,
):
    """A bank or card charge (fee, finance charge, late charge, FX fee) — a financing cost, not spending.
    `reversal=True` records the issuer crediting a charge back (e.g. a waived late fee)."""
    _positive(amount)
    if account_code not in FINANCING_COST_CODES:
        raise Unprocessable("charge_code_invalid", "Choose a type of bank or card charge.")
    fa = get_account(db, account_id)
    sign = -1 if reversal else 1
    lines = [ledger.Line(account_code, sign * amount, "accrual"), _source_line(fa, sign * amount)]
    return record_event(
        db,
        kind="charge_reversal" if reversal else "charge",
        on=on,
        description=description,
        gross=amount,
        lines=lines,
        payment_account_id=fa.id,
        payload={"account_code": account_code},
    )


# ------------------------------------------------------------------ corrections
def _live_journals(db: Session, event_id: uuid.UUID, roles: tuple[str, ...] | None = None) -> list[Journal]:
    """Journals of an event that still count: not settlements, not reversals, not already reversed. Newest first."""
    q = select(EventJournalLink.journal_id).where(
        EventJournalLink.event_id == event_id, EventJournalLink.role.not_in(("settlement", "reversal"))
    )
    if roles:
        q = q.where(EventJournalLink.role.in_(roles))
    out = []
    for (jid,) in db.execute(q):
        j = db.get(Journal, jid)
        if j.kind != "reversal" and not ledger.is_reversed(db, jid):
            out.append(j)
    return sorted(out, key=lambda j: (j.posted_at, j.id), reverse=True)


def _has_live_settlements(db: Session, event_id: uuid.UUID) -> bool:
    portions = db.scalars(select(EventPortion.id).where(EventPortion.event_id == event_id))
    return any(settled_amount(db, pid) > ZERO for pid in portions)


def reverse_event(
    db: Session,
    event_id: uuid.UUID,
    reason: str,
    on: date,
    *,
    correction_group_id: uuid.UUID | None = None,
    allow_reconciled: bool = False,
) -> Journal:
    """INV-09c: audited mirror of every journal of the event that still counts (newest first), plus the
    bookkeeping that depends on it (paybacks, set-aside money status, pay records, loan allocations).
    `allow_reconciled` is used ONLY by the statement correction workflow (INV-09b), always together with a
    corrected replacement in the same correction group."""
    from finsight.commitments.service import refresh_for_journals as refresh_commitments
    from finsight.funds.service import refresh_fund_statuses
    from finsight.income.service import after_reversal as income_after
    from finsight.income.service import before_reversal as income_before

    ev = get_event(db, event_id)
    if is_event_reversed(db, event_id):
        raise Conflict("already_reversed", "This transaction has already been reversed.")
    if _has_live_settlements(db, event_id):
        raise Conflict("has_settlements", "Paybacks were recorded against this purchase. Reverse those first.")
    roles = None
    if ev.kind == "loan_payment":
        pj = primary_journal(db, event_id)
        if pj.kind == "loan_payment_unallocated":
            from finsight.loans.service import awaiting

            loan = get_account(db, uuid.UUID(ev.payload["loan_account_id"]))
            if awaiting(db, loan) < ev.gross_amount:
                raise Conflict(
                    "loan_payment_allocated",
                    "Part of this payment has been split into principal and interest. Reverse the breakdown first.",
                )
    if ev.kind in ("salary", "payslip"):
        roles = income_before(db, ev)
    jids = _live_journals(db, event_id, roles)
    if not jids:
        raise Conflict("nothing_to_reverse", "Nothing on this transaction is left to reverse.")
    group = correction_group_id or uuid.uuid7()
    touched_funds: set[uuid.UUID] = set()
    last = None
    for j in jids:
        touched_funds |= {f for (f,) in db.execute(select(Posting.fund_id).where(Posting.journal_id == j.id)) if f}
        last = ledger.reverse_journal(
            db, j.id, reason, on, allow_reconciled_reversal=allow_reconciled, correction_group_id=group
        )
        link(db, event_id, last.id, "reversal")
    refresh_fund_statuses(db, touched_funds)
    refresh_commitments(db, [j.id for j in jids])
    if ev.kind in ("salary", "payslip"):
        income_after(db, ev)
    return last


def recategorise(db: Session, event_id: uuid.UUID, category_code: str, on: date) -> Journal:
    new = _category(category_code)
    ev = get_event(db, event_id)
    if is_event_reversed(db, event_id):
        raise Conflict("already_reversed", "This transaction has been reversed, so it can't be recategorised.")
    pj = primary_journal(db, event_id)
    exp = [
        p
        for p in db.scalars(select(Posting).where(Posting.journal_id == pj.id))
        if p.amount > 0 and (p.line_role == "accrual") and str(_code(db, p)) in SPENDING_CATEGORIES
    ]
    current = {}
    for p in exp:
        current[_code(db, p)] = current.get(_code(db, p), ZERO) + p.amount
    # include earlier recategorisations
    for (jid,) in db.execute(
        select(EventJournalLink.journal_id).where(
            EventJournalLink.event_id == event_id, EventJournalLink.role == "correction"
        )
    ):
        for p in db.scalars(select(Posting).where(Posting.journal_id == jid)):
            c = _code(db, p)
            if c in SPENDING_CATEGORIES:
                current[c] = current.get(c, ZERO) + p.amount
    lines = []
    for c, amt in current.items():
        if amt != ZERO and c != new:
            lines += [ledger.Line(new, amt, "reclassification"), ledger.Line(c, -amt, "reclassification")]
    if not lines:
        raise Unprocessable("nothing_to_change", "It's already in that category.")
    j = ledger.post_journal(
        db, ledger.JournalDraft(on, "recategorise", lines, corrects_journal_id=pj.id), event_id=ev.id
    )
    link(db, event_id, j.id, "correction")
    ev.payload = {**(ev.payload or {}), "category_code": new}
    return j


def _code(db: Session, p: Posting) -> str:
    from finsight.ledger.models import LedgerAccount

    return db.get(LedgerAccount, p.ledger_account_id).code


def confirm(db: Session, event_id: uuid.UUID) -> int:
    n = 0
    for (jid,) in db.execute(select(EventJournalLink.journal_id).where(EventJournalLink.event_id == event_id)):
        n += ledger.set_evidence(db, jid, "user_confirmed", "confirmed against bank app")
    return n
