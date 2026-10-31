"""Money set aside: unresolved ownership, held for others, my own earmarks (ADR-0003, AQ-06, CR-002/008).

Rules: cash never leaves its real account by classification (INV-09a); the fund-tagged cash always equals
what is owed/unresolved (F3); classification can be partial (FR-PASS-09) and can include money already
spent from the unresolved amount (FR-PASS-10).
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.accounts.service import get_account, get_or_create_counterparty
from finsight.core.errors import NotFound, Unprocessable
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.ledger.chart import SPENDING_CATEGORIES
from finsight.ledger.models import Fund, LedgerAccount, Posting
from finsight.transactions.models import EventPortion, TransactionEvent
from finsight.transactions.service import INCOME_CODES, link, record_event

CLASSIFY_AS = ("held_for_others", "owned_gift_earmarked", "owned_gift_free", "income", "loan", "reimbursement")


def get_fund(db: Session, fund_id: uuid.UUID) -> Fund:
    f = db.get(Fund, fund_id, with_for_update=True)  # serialise concurrent use of the same money
    if f is None:
        raise NotFound("fund_not_found", "That money set aside doesn't exist.")
    return f


def cash_by_account(db: Session, fund_id: uuid.UUID) -> list[tuple[uuid.UUID, Decimal]]:
    rows = db.execute(
        select(Posting.ledger_account_id, func.sum(Posting.amount))
        .join(LedgerAccount)
        .where(Posting.fund_id == fund_id, LedgerAccount.is_liquid.is_(True))
        .group_by(Posting.ledger_account_id)
    )
    return [(a, Decimal(v)) for a, v in rows if Decimal(v) != ZERO]


def _maybe_resolve(db: Session, f: Fund) -> None:
    """Fund status follows its balances: resolved when nothing is left, open again if a reversal restores money."""
    db.flush()
    empty = ledger.fund_cash(db, f.id) == ZERO and ledger.fund_offset(db, f) == ZERO
    if empty and f.status == "open":
        f.status = "resolved"
        f.resolved_at = datetime.now(UTC)
    elif not empty and f.status == "resolved":
        f.status = "open"
        f.resolved_at = None
    db.flush()


def refresh_fund_statuses(db: Session, fund_ids: set[uuid.UUID]) -> None:
    for fid in fund_ids:
        _maybe_resolve(db, db.get(Fund, fid))


def _cash_in_account(db: Session, f: Fund, fa) -> Decimal:
    return dict(cash_by_account(db, f.id)).get(fa.ledger_account_id, ZERO)


def _retag(
    lines: list[ledger.Line], db: Session, from_fund: uuid.UUID, amount: Decimal, to_fund: uuid.UUID | None
) -> None:
    """Fund movement on the same account(s); net zero per account (F4)."""
    left = amount
    for acc_id, cash in cash_by_account(db, from_fund):
        take = min(left, cash)
        if take <= ZERO:
            continue
        lines += [
            ledger.Line(acc_id, take, "fund_movement", fund_id=to_fund),
            ledger.Line(acc_id, -take, "fund_movement", fund_id=from_fund),
        ]
        left -= take
        if left == ZERO:
            break
    if left != ZERO:
        raise Unprocessable("fund_overdrawn", "There isn't that much of this money left.")


# ------------------------------------------------------------------ T08 unknown money received
def receive_unknown(
    db: Session, *, on: date, amount: Decimal, to_account_id: uuid.UUID, from_name: str | None, note: str | None
):
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount must be more than RM0.00.")
    fa = get_account(db, to_account_id)
    if not fa.is_liquid:
        raise Unprocessable("account_invalid", "Money arrives in a bank, cash or eWallet account.")
    cp = get_or_create_counterparty(db, from_name) if from_name else None
    f = Fund(
        kind="unresolved",
        label=note or (f"From {from_name}" if from_name else "Money received"),
        counterparty_id=cp.id if cp else None,
        offset_account_id=ledger.account_by_code(db, "9100").id,
    )
    db.add(f)
    db.flush()
    lines = [
        ledger.Line(fa.ledger_account_id, amount, "cash_movement", fund_id=f.id),
        ledger.Line("9100", -amount, "accrual", fund_id=f.id, counterparty_id=f.counterparty_id),
    ]
    ev, j = record_event(
        db,
        kind="money_received_unknown",
        on=on,
        description=f.label,
        gross=amount,
        lines=lines,
        payment_account_id=fa.id,
        payload={"fund_id": str(f.id)},
    )
    return f, ev, j


# ------------------------------------------------------------------ spending from set-aside money
def spend_from_fund(
    db: Session,
    fund_id: uuid.UUID,
    *,
    on: date,
    amount: Decimal,
    from_account_id: uuid.UUID,
    description: str,
    category_code: str | None = None,
    merchant: str | None = None,
):
    f = get_fund(db, fund_id)
    fa = get_account(db, from_account_id)
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount must be more than RM0.00.")
    if amount > _cash_in_account(db, f, fa):
        raise Unprocessable(
            "fund_overdrawn", f"Only RM{_cash_in_account(db, f, fa)} of this money is in {fa.nickname}."
        )
    m = get_or_create_counterparty(db, merchant, "merchant") if merchant else None
    cash = ledger.Line(fa.ledger_account_id, -amount, "cash_movement", fund_id=f.id)
    if f.kind == "unresolved":  # T08b — nature decided at classification
        lines = [ledger.Line("9100", amount, "accrual", fund_id=f.id), cash]
        portions = None
    elif f.kind == "held_for_others":  # T10 on behalf — not my spending
        lines = [ledger.Line("2400", amount, "accrual", fund_id=f.id, counterparty_id=f.counterparty_id), cash]
        portions = [EventPortion(portion="on_behalf", counterparty_id=f.counterparty_id, amount=amount)]
    elif f.kind == "owned_earmark":  # T10 my expense funded by the earmark
        cat = category_code or "5599"
        if cat not in SPENDING_CATEGORIES:
            raise Unprocessable("category_invalid", "Choose a spending category.")
        lines = [ledger.Line(cat, amount, "accrual"), cash]
        portions = [EventPortion(portion="gift_funded", category_code=cat, amount=amount)]
    else:
        raise Unprocessable("fund_kind_invalid", "This money can't be spent this way.")
    ev, j = record_event(
        db,
        kind="fund_spend",
        on=on,
        description=description,
        gross=amount,
        lines=lines,
        merchant_id=m.id if m else None,
        payment_account_id=fa.id,
        portions=portions,
        payload={"fund_id": str(f.id), "fund_kind": f.kind, "category_code": category_code},
    )
    _maybe_resolve(db, f)
    return ev, j


def unattached_outflows(db: Session, f: Fund) -> list[Posting]:
    """Outflows paid from unresolved money not yet reclassified by a classification."""
    nine = ledger.account_by_code(db, "9100").id
    outs = list(
        db.scalars(
            select(Posting).where(
                Posting.fund_id == f.id,
                Posting.ledger_account_id == nine,
                Posting.amount > 0,
                Posting.line_role == "accrual",
                Posting.category_tag.is_(None),
            )
        )
    )
    from finsight.transactions.service import is_event_reversed

    used: set[str] = set()
    for ev in db.scalars(select(TransactionEvent).where(TransactionEvent.kind == "classify_unresolved")):
        if ev.payload.get("fund_id") == str(f.id) and not is_event_reversed(db, ev.id):
            used |= set(ev.payload.get("outflow_posting_ids", []))
    return [p for p in outs if str(p.id) not in used]


# ------------------------------------------------------------------ T09 classify (partial allowed)
def classify(
    db: Session,
    fund_id: uuid.UUID,
    *,
    on: date,
    as_: str,
    amount: Decimal | None = None,
    person: str | None = None,
    purpose_label: str | None = None,
    income_code: str | None = None,
    loan_account_id: uuid.UUID | None = None,
    outflows: list[dict] | None = None,
):
    f = get_fund(db, fund_id)
    if f.kind != "unresolved" or f.status != "open":
        raise Unprocessable("not_unresolved", "Only money with unknown ownership can be classified.")
    if as_ not in CLASSIFY_AS:
        raise Unprocessable("classification_invalid", "Choose what this money is.")
    remaining_cash = ledger.fund_cash(db, f.id)
    a = remaining_cash if amount is None else amount
    if a < ZERO or a > remaining_cash:
        raise Unprocessable("amount_invalid", f"You can classify up to RM{remaining_cash}.")
    pending = {str(p.id): p for p in unattached_outflows(db, f)}
    attach = outflows or []
    for o in attach:
        if o["posting_id"] not in pending:
            raise Unprocessable("outflow_invalid", "That payment isn't waiting for classification.")
    if a == ZERO and not attach:
        raise Unprocessable("amount_invalid", "Nothing to classify.")
    outflow_total = sum((pending[o["posting_id"]].amount for o in attach), ZERO)
    received = a + outflow_total
    cp = get_or_create_counterparty(db, person) if person else None
    cp_id = cp.id if cp else f.counterparty_id

    new_fund: Fund | None = None
    lines: list[ledger.Line] = [ledger.Line("9100", received, "reclassification", fund_id=f.id)]
    if as_ == "held_for_others":
        new_fund = Fund(
            kind="held_for_others",
            label=purpose_label or f.label,
            counterparty_id=cp_id,
            offset_account_id=ledger.account_by_code(db, "2400").id,
        )
        db.add(new_fund)
        db.flush()
        lines.append(ledger.Line("2400", -received, "reclassification", fund_id=new_fund.id, counterparty_id=cp_id))
    elif as_ in ("owned_gift_earmarked", "owned_gift_free"):
        lines.append(ledger.Line("4400", -received, "reclassification", counterparty_id=cp_id))
        if as_ == "owned_gift_earmarked":
            new_fund = Fund(kind="owned_earmark", label=purpose_label or f.label, counterparty_id=cp_id)
            db.add(new_fund)
            db.flush()
    elif as_ == "income":
        if income_code not in INCOME_CODES:
            raise Unprocessable("income_code_invalid", "Choose an income type.")
        lines.append(ledger.Line(income_code, -received, "reclassification"))
    elif as_ == "loan":
        loan = get_account(db, loan_account_id) if loan_account_id else None
        if loan is None or loan.kind != "loan":
            raise Unprocessable("loan_required", "Choose the loan account this money belongs to.")
        lines.append(ledger.Line(loan.ledger_account_id, -received, "reclassification"))
    elif as_ == "reimbursement":
        if not cp_id:
            raise Unprocessable("person_required", "Say who paid you back.")
        lines.append(ledger.Line("1310", -received, "reclassification", counterparty_id=cp_id))

    for o in attach:  # money already spent from it (FR-PASS-10)
        p = pending[o["posting_id"]]
        lines.append(ledger.Line("9100", -p.amount, "reclassification", fund_id=f.id))
        if o["as"] == "on_behalf":
            if new_fund is None or new_fund.kind != "held_for_others":
                raise Unprocessable("outflow_invalid", "Payments on someone's behalf need 'holding for someone'.")
            lines.append(ledger.Line("2400", p.amount, "reclassification", fund_id=new_fund.id, counterparty_id=cp_id))
        elif o["as"] == "my_expense":
            cat = o.get("category_code") or "5599"
            if cat not in SPENDING_CATEGORIES:
                raise Unprocessable("category_invalid", "Choose a spending category.")
            lines.append(ledger.Line(cat, p.amount, "reclassification"))
        else:
            raise Unprocessable("outflow_invalid", "Say whether the payment was for them or for you.")

    if a > ZERO:
        _retag(lines, db, f.id, a, new_fund.id if new_fund else None)

    ev = TransactionEvent(
        kind="classify_unresolved",
        effective_date=on,
        description=f"Classified: {f.label}",
        gross_amount=received,
        payload={
            "fund_id": str(f.id),
            "as": as_,
            "amount": str(a),
            "new_fund_id": str(new_fund.id) if new_fund else None,
            "outflow_posting_ids": [o["posting_id"] for o in attach],
        },
    )
    db.add(ev)
    db.flush()
    j = ledger.post_journal(db, ledger.JournalDraft(on, "classify_unresolved", lines), event_id=ev.id)
    link(db, ev.id, j.id, "primary")
    _maybe_resolve(db, f)
    return ev, j, new_fund


# ------------------------------------------------------------------ release / return / earmark
def release(db: Session, fund_id: uuid.UUID, *, on: date, amount: Decimal | None = None):
    f = get_fund(db, fund_id)
    if f.kind != "owned_earmark":
        raise Unprocessable("fund_kind_invalid", "Only your own set-aside money can be released.")
    a = ledger.fund_cash(db, f.id) if amount is None else amount
    lines: list[ledger.Line] = []
    _retag(lines, db, f.id, a, None)
    ev, j = _system_event(db, "fund_movement", on, f"Released: {f.label}", a, lines, f)
    _maybe_resolve(db, f)
    return ev, j


def return_money(db: Session, fund_id: uuid.UUID, *, on: date, amount: Decimal, from_account_id: uuid.UUID):
    f = get_fund(db, fund_id)
    fa = get_account(db, from_account_id)
    if amount <= ZERO or amount > _cash_in_account(db, f, fa):
        raise Unprocessable(
            "fund_overdrawn", f"Only RM{_cash_in_account(db, f, fa)} of this money is in {fa.nickname}."
        )
    cash = ledger.Line(fa.ledger_account_id, -amount, "cash_movement", fund_id=f.id)
    if f.kind == "held_for_others":
        lines = [ledger.Line("2400", amount, "accrual", fund_id=f.id, counterparty_id=f.counterparty_id), cash]
    elif f.kind == "unresolved":
        lines = [ledger.Line("9100", amount, "accrual", fund_id=f.id, category_tag="returned"), cash]
    elif f.kind == "owned_earmark":
        lines = [ledger.Line("4400", amount, "accrual", counterparty_id=f.counterparty_id), cash]
    else:
        raise Unprocessable("fund_kind_invalid", "This money can't be returned.")
    ev, j = record_event(
        db,
        kind="fund_return",
        on=on,
        description=f"Returned: {f.label}",
        gross=amount,
        lines=lines,
        payment_account_id=fa.id,
        payload={"fund_id": str(f.id)},
    )
    _maybe_resolve(db, f)
    return ev, j


def earmark_own(db: Session, *, on: date, account_id: uuid.UUID, amount: Decimal, label: str):
    fa = get_account(db, account_id)
    if not fa.is_liquid:
        raise Unprocessable("account_invalid", "Set aside money from a bank, cash or eWallet account.")
    db.get(type(fa), fa.id, with_for_update=True)  # serialise concurrent earmarks on one account
    free = ledger.balance(db, fa.ledger_account_id, free_only=True)
    if amount <= ZERO or amount > free:
        raise Unprocessable("fund_overdrawn", f"Only RM{free} is free to set aside in {fa.nickname}.")
    f = Fund(kind="owned_earmark", label=label)
    db.add(f)
    db.flush()
    lines = [
        ledger.Line(fa.ledger_account_id, amount, "fund_movement", fund_id=f.id),
        ledger.Line(fa.ledger_account_id, -amount, "fund_movement"),
    ]
    ev, j = _system_event(db, "fund_movement", on, f"Set aside: {label}", amount, lines, f)
    return f, ev, j


def _system_event(db, kind, on, description, amount, lines, f):
    ev = TransactionEvent(
        kind=kind, effective_date=on, description=description, gross_amount=amount, payload={"fund_id": str(f.id)}
    )
    db.add(ev)
    db.flush()
    j = ledger.post_journal(db, ledger.JournalDraft(on, kind, lines), event_id=ev.id)
    link(db, ev.id, j.id, "primary")
    return ev, j


def list_funds(db: Session, status: str | None = "open") -> list[dict]:
    q = select(Fund)
    if status:
        q = q.where(Fund.status == status)
    out = []
    for f in db.scalars(q.order_by(Fund.created_at)):
        out.append(
            {
                "id": str(f.id),
                "kind": f.kind,
                "label": f.label,
                "status": f.status,
                "counterparty_id": str(f.counterparty_id) if f.counterparty_id else None,
                "cash_balance": ledger.fund_cash(db, f.id),
                "offset_balance": -ledger.fund_offset(db, f) if f.offset_account_id else None,
                "pending_outflows": [{"posting_id": str(p.id), "amount": p.amount} for p in unattached_outflows(db, f)]
                if f.kind == "unresolved"
                else [],
                "accounts": [{"ledger_account_id": str(a), "amount": v} for a, v in cash_by_account(db, f.id)],
            }
        )
    return out
