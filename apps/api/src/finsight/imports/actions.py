"""Accepted statement rows → the existing domain services (the same ones manual entry uses).
`imports` never builds journals; each action is one service call, so every Phase 1 rule and invariant applies."""

import uuid
from datetime import date

from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.core.errors import Unprocessable
from finsight.funds import service as funds
from finsight.imports.models import StatementLine
from finsight.income import service as income
from finsight.income.models import IncomeRecord
from finsight.loans import service as loans
from finsight.transactions import service as tx
from finsight.transactions.models import TransactionEvent

LIQUID = ("bank", "cash", "ewallet")


def _uuid(params: dict, key: str, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(params[key]))
    except KeyError, ValueError:
        raise Unprocessable("decision_incomplete", f"Choose {what}.") from None


def _need(ok: bool, ln: StatementLine, msg: str) -> None:
    if not ok:
        raise Unprocessable("action_not_allowed", f"Row {ln.line_no}: {msg}")


def execute(db: Session, action: str, params: dict, fa: FinancialAccount, ln: StatementLine) -> TransactionEvent:
    on, amt, desc, debit = ln.txn_date, ln.amount, ln.description, ln.direction == "debit"
    match action:
        case "spend":
            _need(debit, ln, "spending must be money going out.")
            ev, _ = tx.spend(
                db,
                on=on,
                amount=amt,
                from_account_id=fa.id,
                category_code=params.get("category_code"),
                description=desc,
                merchant=params.get("merchant"),
            )
        case "refund":
            _need(not debit, ln, "a refund is money coming in.")
            ev, _ = tx.refund(
                db,
                on=on,
                amount=amt,
                to_account_id=fa.id,
                category_code=params.get("category_code"),
                description=desc,
                merchant=params.get("merchant"),
            )
        case "charge" | "charge_reversal":
            _need(debit == (action == "charge"), ln, "a charge goes out; a charge reversal comes back.")
            ev, _ = tx.charge(
                db,
                on=on,
                amount=amt,
                account_id=fa.id,
                account_code=params.get("account_code", ""),
                description=desc,
                reversal=action == "charge_reversal",
            )
        case "income_other":
            _need(not debit and fa.kind in LIQUID, ln, "income arrives in a bank, cash or eWallet account.")
            ev, _ = tx.income_other(
                db,
                on=on,
                amount=amt,
                to_account_id=fa.id,
                income_code=params.get("income_code", "4290"),
                description=desc,
            )
        case "unknown_money":
            _need(not debit and fa.kind in LIQUID, ln, "unknown money arrives in a bank, cash or eWallet account.")
            _, ev, _ = funds.receive_unknown(
                db, on=on, amount=amt, to_account_id=fa.id, from_name=params.get("from_name"), note=desc
            )
        case "transfer":
            other = _uuid(params, "other_account_id", "the other account")
            src, dst = (fa.id, other) if debit else (other, fa.id)
            ev, _ = tx.transfer(db, on=on, amount=amt, from_account_id=src, to_account_id=dst, description=desc)
        case "ewallet_reload":
            other = _uuid(params, "other_account_id", "the other account")
            if fa.kind == "ewallet" and not debit:
                ev, _ = tx.ewallet_reload(
                    db, on=on, amount=amt, ewallet_account_id=fa.id, funding_account_id=other, fee=None
                )
            else:
                _need(debit, ln, "a reload leaves the bank or card and arrives in the eWallet.")
                ev, _ = tx.ewallet_reload(
                    db, on=on, amount=amt, ewallet_account_id=other, funding_account_id=fa.id, fee=None
                )
        case "card_repayment":
            other = _uuid(params, "other_account_id", "the other account")
            if fa.kind == "credit_card":
                _need(not debit, ln, "a card payment reduces what you owe.")
                ev, _ = tx.card_repayment(db, on=on, amount=amt, card_account_id=fa.id, from_account_id=other)
            else:
                _need(debit, ln, "a card payment leaves the bank.")
                ev, _ = tx.card_repayment(db, on=on, amount=amt, card_account_id=other, from_account_id=fa.id)
        case "bnpl_instalment":  # AT-43: settles the instalment; the purchase was recognised once, at the plan
            from finsight.bnpl import service as bnpl

            _need(debit, ln, "a BNPL repayment leaves this account.")
            inst = bnpl.pay_instalment(
                db, _uuid(params, "instalment_id", "the BNPL instalment"), on=on, from_account_id=fa.id, amount=amt
            )
            ev = db.get(TransactionEvent, inst.paid_event_id)
        case "loan_repayment":
            _need(debit, ln, "a loan payment leaves the account.")
            ev, _ = loans.loan_payment(
                db,
                on=on,
                amount=amt,
                loan_account_id=_uuid(params, "loan_account_id", "the loan"),
                from_account_id=fa.id,
                split=params.get("split"),
            )
        case "reimbursement":
            _need(not debit, ln, "a payback is money coming in.")
            ev, _ = tx.reimbursement_received(
                db,
                on=on,
                amount=amt,
                to_account_id=fa.id,
                counterparty_id=_uuid(params, "counterparty_id", "who paid you back"),
                settles=params.get("settles"),
            )
        case "salary":
            _need(not debit, ln, "salary is money coming in.")
            ev = _salary(db, params, fa, ln, on)
        case _:
            raise Unprocessable("action_invalid", f"Row {ln.line_no}: choose what this row is.")
    return ev


def _salary(db: Session, params: dict, fa: FinancialAccount, ln: StatementLine, on: date) -> TransactionEvent:
    """Salary counted once (INV-07): link to the existing pay record (payslip first) or start a provisional one."""
    deposit = {"account_id": fa.id, "date": on, "amount": ln.amount}
    if params.get("record_id"):
        rec = income.link_deposit(db, _uuid(params, "record_id", "the pay record"), deposit)
    else:
        if not params.get("period_start") or not params.get("period_end"):
            raise Unprocessable("decision_incomplete", f"Row {ln.line_no}: give the pay period (never guessed).")
        rec = income.create_record(
            db,
            source_id=_uuid(params, "income_source_id", "the income source"),
            period_start=date.fromisoformat(str(params["period_start"])),
            period_end=date.fromisoformat(str(params["period_end"])),
            deposit=deposit,
        )
    rec = db.get(IncomeRecord, rec.id)
    return db.get(TransactionEvent, rec.deposit_event_id)
