"""Loan payments with known or unknown principal/interest split (CR-003, T14/T14a/T14b, INV-12)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.accounts.service import get_account, latest_reported
from finsight.core.errors import Unprocessable
from finsight.core.money import ZERO
from finsight.ledger import service as ledger
from finsight.transactions.service import record_event

REPORTED_KINDS = ("lender_outstanding", "settlement_quote", "contractual_obligation", "unbilled_charges")


def _loan(db: Session, loan_account_id: uuid.UUID) -> FinancialAccount:
    loan = get_account(db, loan_account_id)
    if loan.kind != "loan":
        raise Unprocessable("not_loan", "Choose a loan or financing account.")
    return loan


def _split_lines(db: Session, loan: FinancialAccount, split: dict, role: str) -> tuple[list[ledger.Line], Decimal]:
    principal = split.get("principal") or ZERO
    interest = split.get("interest_profit") or ZERO
    accrued = split.get("accrued") or ZERO
    fees = split.get("fees") or ZERO
    if min(principal, interest, accrued, fees) < ZERO:
        raise Unprocessable("amount_invalid", "Split amounts can't be negative.")
    lines = []
    if principal:
        lines.append(ledger.Line(loan.ledger_account_id, principal, role))
    if interest:
        lines.append(ledger.Line("5940", interest, role))
    if accrued:
        lines.append(ledger.Line(loan.accrued_account_id, accrued, role))
    if fees:
        lines.append(ledger.Line("5990", fees, role))
    return lines, principal + interest + accrued + fees


def loan_payment(
    db: Session,
    *,
    on: date,
    amount: Decimal,
    loan_account_id: uuid.UUID,
    from_account_id: uuid.UUID,
    split: dict | None = None,
):
    loan, src = _loan(db, loan_account_id), get_account(db, from_account_id)
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount must be more than RM0.00.")
    if not src.is_liquid:
        raise Unprocessable("funding_invalid", "Pay the loan from a bank, cash or eWallet account.")
    cash = ledger.Line(src.ledger_account_id, -amount, "cash_movement")
    if split:  # T14: authoritative split known
        lines, total = _split_lines(db, loan, split, "accrual")
        if total != amount:
            raise Unprocessable("split_mismatch", f"The breakdown adds up to RM{total}, but you paid RM{amount}.")
        kind = "loan_payment"
    else:  # T14a: awaiting allocation
        lines = [ledger.Line("9200", amount, "accrual", ref_account_id=loan.id)]
        kind = "loan_payment_unallocated"
    return record_event(
        db,
        kind="loan_payment",
        on=on,
        description=f"{loan.nickname} payment",
        gross=amount,
        lines=[*lines, cash],
        payment_account_id=src.id,
        journal_kind=kind,
        payload={"loan_account_id": str(loan.id), "split_known": bool(split)},
    )


def awaiting(db: Session, loan: FinancialAccount) -> Decimal:
    return ledger.balance(db, ledger.account_by_code(db, "9200").id, ref_account_id=loan.id)


def allocate(db: Session, *, on: date, loan_account_id: uuid.UUID, split: dict, note: str | None = None):
    """T14b: no cash lines; moves 9200 → principal / accrued / interest / fees."""
    loan = _loan(db, loan_account_id)
    db.get(FinancialAccount, loan.id, with_for_update=True)  # serialise allocations against the same loan
    lines, total = _split_lines(db, loan, split, "reclassification")
    pending = awaiting(db, loan)
    if total <= ZERO or total > pending:
        raise Unprocessable("allocation_invalid", f"You can allocate up to RM{pending} for this loan.")
    lines.append(ledger.Line("9200", -total, "reclassification", ref_account_id=loan.id))
    return record_event(
        db,
        kind="loan_allocation",
        on=on,
        description=f"{loan.nickname} payment breakdown",
        gross=total,
        lines=lines,
        journal_kind="loan_allocation",
        payload={"loan_account_id": str(loan.id), "note": note},
    )


def accrue(db: Session, *, on: date, loan_account_id: uuid.UUID, amount: Decimal):
    loan = _loan(db, loan_account_id)
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount must be more than RM0.00.")
    lines = [ledger.Line("5940", amount, "accrual"), ledger.Line(loan.accrued_account_id, -amount, "accrual")]
    return record_event(
        db,
        kind="loan_accrual",
        on=on,
        description=f"{loan.nickname} interest/profit due",
        gross=amount,
        lines=lines,
        journal_kind="loan_accrual",
        payload={"loan_account_id": str(loan.id)},
    )


def loan_view(db: Session, loan: FinancialAccount) -> dict:
    principal = -ledger.balance(db, loan.ledger_account_id)
    accrued = -ledger.balance(db, loan.accrued_account_id) if loan.accrued_account_id else ZERO
    pending = awaiting(db, loan)
    reported = {}
    gaps = []
    for k in REPORTED_KINDS:
        rf = latest_reported(db, loan.id, k)
        if rf:
            reported[k] = {"amount": rf.amount, "as_of": rf.as_of.isoformat()}
            if k == "lender_outstanding":
                ours = -ledger.balance(db, loan.ledger_account_id, rf.as_of) - ledger.balance(
                    db, loan.accrued_account_id, rf.as_of
                )
                if ours != rf.amount:
                    gaps.append({"kind": k, "lender": rf.amount, "finsight": ours, "difference": rf.amount - ours})
    return {
        "id": str(loan.id),
        "nickname": loan.nickname,
        "loan_type": loan.loan_type,
        "is_islamic": loan.is_islamic,
        "verified_principal": principal,
        "accrued_due": accrued,
        "awaiting_allocation": pending,
        "provisional": pending != ZERO,
        "remaining_balance_range": [principal - pending, principal] if pending else [principal, principal],
        "reported": reported,
        "gaps": gaps,
        "wording": "profit" if loan.is_islamic else "interest",
    }
