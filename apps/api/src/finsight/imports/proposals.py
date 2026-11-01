"""Deterministic proposals for staged statement lines (design D5/D6, C3/C5). Never AI, never posted by itself.

Precedence: exact duplicate → match candidates → parser line type → the owner's own earlier decision → default.
Anything that looks like a transfer (eWallet reload, own-account transfer, card payment, loan payment, ATM) is
NEVER defaulted to spending: it is marked `needs_decision`, so a card → TNG reload can't be counted as spending.
Match candidates always need the owner's confirmation: equal amounts alone never force a match (AT-09)."""

import hashlib
import re
import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.imports.models import DescriptionRule, Statement, StatementLine, StatementLineLink
from finsight.ledger import service as ledger
from finsight.ledger.models import Journal, Posting
from finsight.transactions.models import TransactionEvent

MATCH_DAYS_BEFORE, MATCH_DAYS_AFTER = 3, 5  # the manual entry may be dated up to 3 days before / 5 after the row
TRANSFER_HINTS = [
    (
        re.compile(
            r"\b(TNG|TOUCH\s*'?\s*N\s*'?\s*GO|TOUCHNGO|E-?WALLET|BOOST|GRABPAY|SHOPEEPAY|RELOAD|TOP\s*-?\s*UP)\b"
        ),
        "ewallet_reload",
        "Looks like an eWallet reload — not spending.",
    ),
    (
        re.compile(
            r"\b(PAYMENT\s*-?\s*THANK\s*YOU|PAYMENT\s+RECEIVED|CC\s+PAYMENT|CARD\s+PAYMENT|AUTOPAY)\b"
            r"|\b(PAYMENT|PYMT|BAYARAN)\s+TO\b.*\b(CARD|KAD|AMEX|VISA|MASTERCARD)\b"
        ),
        "card_repayment",
        "Looks like a credit card payment — not spending.",
    ),
    (
        re.compile(r"\b(LOAN|FINANCING|MORTGAGE|PINJAMAN|ASB)\b"),
        "loan_repayment",
        "Looks like a loan or financing payment.",
    ),
    (re.compile(r"\b(ATM|CASH\s+WITHDRAWAL|CDM)\b"), "transfer", "Looks like a cash withdrawal — not spending."),
    (
        re.compile(r"\b(DUITNOW|IBG|IBFT|INSTANT\s+TRANSFER|FUND\s+TRANSFER|TRANSFER|TRF|FPX)\b"),
        "transfer",
        "Looks like a transfer — choose where it went.",
    ),
]
SALARY_HINT = re.compile(r"\b(SALARY|GAJI|PAYROLL|SAL\b)")
CARD_TYPE_ACCOUNTS = {"fee": "5920", "interest_charge": "5910", "fx_fee": "5960"}


def normalise(desc: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", desc.upper()).strip()


def fingerprint(account_id: uuid.UUID | None, ln: StatementLine, ordinal: int) -> str:
    key = f"{account_id}|{ln.txn_date}|{ln.amount}|{ln.direction}|{normalise(ln.description)}|{ordinal}"
    return hashlib.sha256(key.encode()).hexdigest()


def signed(ln: StatementLine) -> Decimal:
    """The posting amount this row means on its own account's ledger leaf (asset and liability alike)."""
    return ln.amount if ln.direction == "credit" else -ln.amount


def assign_fingerprints(st: Statement, lines: list[StatementLine]) -> None:
    seen: dict[tuple, int] = {}
    for ln in lines:
        k = (ln.txn_date, ln.amount, ln.direction, normalise(ln.description))
        seen[k] = seen.get(k, 0) + 1
        ln.fingerprint = fingerprint(st.financial_account_id, ln, seen[k])


def _linked_elsewhere(db: Session, st: Statement, fp: str):
    """A line with the same fingerprint, in another live statement, already backs a posting → duplicate (C3)."""
    return db.execute(
        select(StatementLineLink, StatementLine, Statement)
        .join(StatementLine, StatementLine.id == StatementLineLink.statement_line_id)
        .join(Statement, Statement.id == StatementLine.statement_id)
        .where(StatementLine.fingerprint == fp, Statement.id != st.id, Statement.status != "rejected")
        .limit(1)
    ).first()


def candidates(db: Session, st: Statement, ln: StatementLine, fa: FinancialAccount) -> list[dict]:
    """Existing postings on this account that could be this row: same signed amount, close date, not reversed,
    not a reversal, and not already evidenced by a different transaction (C5: one leg per row)."""
    q = (
        select(Posting, Journal)
        .join(Journal, Journal.id == Posting.journal_id)
        .where(
            Posting.ledger_account_id == fa.ledger_account_id,
            Posting.amount == signed(ln),
            Posting.line_role == "cash_movement",
            Journal.effective_date >= ln.txn_date - timedelta(days=MATCH_DAYS_BEFORE),
            Journal.effective_date <= ln.txn_date + timedelta(days=MATCH_DAYS_AFTER),
            Journal.reverses_journal_id.is_(None),
            Journal.id.not_in(ledger.reversed_journals()),
        )
    )
    out = []
    for p, j in db.execute(q):
        links = db.scalars(select(StatementLineLink).where(StatementLineLink.posting_id == p.id)).all()
        if any(lk.statement_id == st.id and lk.statement_line_id != ln.id for lk in links):
            continue  # another row of this statement already uses it
        other_fps = {
            db.get(StatementLine, lk.statement_line_id).fingerprint for lk in links if lk.statement_id != st.id
        }
        if other_fps and ln.fingerprint not in other_fps:
            continue  # it is evidence for a different transaction
        ev = db.get(TransactionEvent, p.event_id) if p.event_id else None
        out.append(
            {
                "posting_id": str(p.id),
                "event_id": str(ev.id) if ev else None,
                "kind": ev.kind if ev else j.kind,
                "description": ev.description if ev else (j.memo or j.kind),
                "date": j.effective_date.isoformat(),
                "amount": str(ln.amount),
                "days_apart": (j.effective_date - ln.txn_date).days,
                "evidence": ledger.evidence_status(db, p.id),
            }
        )
    out.sort(key=lambda c: (abs(c["days_apart"]), c["date"]))
    return out


def _hint(db: Session, desc: str, fa: FinancialAccount) -> tuple[str, str, dict] | None:
    """Transfer-like rows. Also: a description naming one of the owner's other accounts (e.g. "PAYMENT TO AMEX")
    is treated as a possible own-account movement, with that account suggested."""
    up = desc.upper()
    suggest: dict = {}
    for other in db.scalars(
        select(FinancialAccount).where(FinancialAccount.id != fa.id, FinancialAccount.archived.is_(False))
    ):
        if len(other.nickname) >= 3 and re.search(rf"\b{re.escape(other.nickname.upper())}\b", up):
            suggest = {"other_account_id": str(other.id)}
            action = {"credit_card": "card_repayment", "ewallet": "ewallet_reload", "loan": "loan_repayment"}.get(
                other.kind, "transfer"
            )
            if action == "loan_repayment":
                suggest = {"loan_account_id": str(other.id)}
            return (
                action,
                f"Mentions your account “{other.nickname}” — probably a movement between your accounts.",
                suggest,
            )
    for rx, action, why in TRANSFER_HINTS:
        if rx.search(up):
            return action, why, suggest
    return None


def propose(db: Session, st: Statement, ln: StatementLine, fa: FinancialAccount | None) -> dict:
    if fa is None:
        return {"action": None, "needs_decision": True, "why": "Choose which account this statement belongs to."}
    dup = _linked_elsewhere(db, st, ln.fingerprint)
    if dup:
        lk, other, ost = dup
        ln.state = "duplicate"
        return {
            "action": "attach",
            "params": {"posting_id": str(lk.posting_id), "link_kind": "duplicate"},
            "needs_decision": False,
            "source": "duplicate",
            "why": f"Already imported from the statement for {ost.period_start} – {ost.period_end} "
            f"(page {other.page or '–'}, row {other.line_no}). Kept as extra evidence; nothing new is posted.",
        }
    ln.state = "staged"
    cands = candidates(db, st, ln, fa)
    if cands:
        return {
            "action": "attach",
            "params": {"posting_id": cands[0]["posting_id"], "link_kind": "matched"},
            "candidates": cands,
            "needs_decision": True,  # the owner confirms every match
            "source": "match",
            "why": f"Same amount as “{cands[0]['description']}” on {cands[0]['date']} already in Finsight. "
            "Confirm it's the same transaction, or record it as new.",
        }
    card = fa.kind == "credit_card"
    hint = _hint(db, ln.description, fa)
    if card and ln.line_type in CARD_TYPE_ACCOUNTS and ln.direction == "debit":
        return _p(
            "charge",
            {"account_code": CARD_TYPE_ACCOUNTS[ln.line_type]},
            "line_type",
            "Card charge printed by the bank.",
        )
    if not card and ln.line_type == "fee" and ln.direction == "debit":
        return _p("charge", {"account_code": "5990"}, "line_type", "Bank charge printed by the bank.")
    if ln.line_type == "interest_earned" and ln.direction == "credit":
        return _p("income_other", {"income_code": "4310"}, "line_type", "Interest / hibah / profit paid by the bank.")
    if ln.line_type in ("payment",) and card and ln.direction == "credit":
        return {
            "action": "card_repayment",
            "params": {},
            "needs_decision": True,
            "source": "line_type",
            "why": "Card payment received — choose the account it was paid from.",
        }
    if ln.line_type == "refund" and ln.direction == "credit":
        return _p("refund", {"category_code": "5599"}, "line_type", "Refund printed by the bank.")
    if ln.line_type in ("instalment", "balance_transfer", "cash_advance", "adjustment", "reversal", "cashback"):
        return {
            "action": None,
            "params": {},
            "needs_decision": True,
            "source": "line_type",
            "why": f"{ln.line_type.replace('_', ' ').capitalize()} — choose how to record it.",
        }
    if ln.direction == "credit" and fa.is_liquid and (rec := _payslip_waiting(db, fa, ln)) is not None:
        return {
            "action": "salary",
            "params": {"record_id": str(rec.id)},
            "needs_decision": True,
            "source": "match",
            "why": f"Same as the expected net pay for {rec.pay_period_start} – {rec.pay_period_end} "
            "(payslip already entered). Confirm to link it, so salary is counted once.",
        }
    if hint:
        return {"action": hint[0], "params": hint[2], "needs_decision": True, "source": "hint", "why": hint[1]}
    rule = db.scalar(
        select(DescriptionRule).where(
            DescriptionRule.financial_account_id == fa.id,
            DescriptionRule.direction == ln.direction,
            DescriptionRule.normalised_description == normalise(ln.description),
        )
    )
    if rule:
        return {
            **rule.treatment,
            "needs_decision": False,
            "source": "your_rule",
            "why": "Same as your earlier decision for this description.",
        }
    if ln.direction == "credit" and SALARY_HINT.search(ln.description.upper()):
        return {
            "action": "salary",
            "params": {},
            "needs_decision": True,
            "source": "hint",
            "why": "Looks like salary — link it to the pay record so it's counted once.",
        }
    if ln.direction == "debit":
        return _p("spend", {"category_code": "5599"}, "default", "Spending, not yet categorised.")
    if fa.is_liquid:
        return _p(
            "unknown_money",
            {},
            "default",
            "Money received from an unknown source: kept as unresolved, not income, until you decide.",
        )
    return {
        "action": None,
        "params": {},
        "needs_decision": True,
        "source": "default",
        "why": "Credit on this account — choose what it was.",
    }


def _payslip_waiting(db: Session, fa: FinancialAccount, ln: StatementLine):
    from finsight.income.models import IncomeRecord, IncomeSource

    return db.scalar(
        select(IncomeRecord)
        .join(IncomeSource, IncomeSource.id == IncomeRecord.income_source_id)
        .where(
            IncomeSource.deposit_account_id == fa.id,
            IncomeRecord.deposit_event_id.is_(None),
            IncomeRecord.net_amount == ln.amount,
        )
        .order_by(IncomeRecord.pay_period_end.desc())
        .limit(1)
    )


def _p(action: str, params: dict, source: str, why: str) -> dict:
    return {"action": action, "params": params, "needs_decision": False, "source": source, "why": why}
