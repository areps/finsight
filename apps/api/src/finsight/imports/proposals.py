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


def fingerprint(account_id: uuid.UUID | None, ln: StatementLine) -> str:
    """Content key of a row. Two rows with the same key are the same transaction only if their printed running
    balances agree (when printed) — identical purchases on one day differ by balance (D-12)."""
    key = f"{account_id}|{ln.txn_date}|{ln.amount}|{ln.direction}|{normalise(ln.description)}"
    return hashlib.sha256(key.encode()).hexdigest()


def same_transaction(a: StatementLine, b: StatementLine) -> bool:
    if a.fingerprint != b.fingerprint:
        return False
    if a.running_balance is not None and b.running_balance is not None:
        return a.running_balance == b.running_balance
    return True


def signed(ln: StatementLine) -> Decimal:
    """The posting amount this row means on its own account's ledger leaf (asset and liability alike)."""
    return ln.amount if ln.direction == "credit" else -ln.amount


def assign_fingerprints(st: Statement, lines: list[StatementLine]) -> None:
    for ln in lines:
        ln.fingerprint = fingerprint(st.financial_account_id, ln)


def _same_row(a: StatementLine, b: StatementLine) -> bool:
    return a.fingerprint == b.fingerprint and a.running_balance == b.running_balance


def align_duplicates(db: Session, st: Statement, lines: list[StatementLine]):
    """Balance-anchored overlap (D-16): rows are duplicates only inside the contiguous run where this statement
    and an earlier one line up, anchored by the printed balance before the first shared row. Content and even the
    running balance can repeat (buy 0.01, refund 0.01, buy 0.01 → the balance returns), so rows are never matched
    one by one.
    → (duplicates {line_id: (link, earlier line, earlier statement, certain)}, statement ids aligned this way),
      or None when this statement lacks an opening balance or running balances (then the ordinal rule applies)."""
    if not lines or st.opening_balance is None or any(ln.running_balance is None for ln in lines):
        return None
    out: dict = {}
    aligned: set = set()
    earlier = db.scalars(
        select(Statement).where(
            Statement.financial_account_id == st.financial_account_id,
            Statement.id != st.id,
            Statement.status != "rejected",
        )
    ).all()
    for a in earlier:
        a_lines = list(
            db.scalars(
                select(StatementLine)
                .where(StatementLine.statement_id == a.id, StatementLine.state != "removed")
                .order_by(StatementLine.line_no)
            )
        )
        if not a_lines or a.opening_balance is None or any(x.running_balance is None for x in a_lines):
            continue
        aligned.add(a.id)
        before_a = [a.opening_balance] + [x.running_balance for x in a_lines]  # balance before A's row j
        before_b = [st.opening_balance] + [x.running_balance for x in lines]
        fits = []
        known = a.period_start is not None and st.period_start is not None
        b_after_a = not known or a.period_start <= st.period_start  # chronology rules out impossible alignments
        a_after_b = not known or st.period_start <= a.period_start
        a_closing = a_lines[-1].running_balance
        # "no overlap at all" is a valid reading when this statement simply continues A
        continues = st.opening_balance == a_closing and (
            not known or a.period_end is None or st.period_start >= a.period_end
        )
        for j in range(len(a_lines) if b_after_a else 0):  # this statement starts inside A, at A's row j
            n = min(len(a_lines) - j, len(lines))
            if before_a[j] == st.opening_balance and all(_same_row(a_lines[j + i], lines[i]) for i in range(n)):
                fits.append([(i, j + i) for i in range(n)])
        for t in range(1, len(lines) if a_after_b else 1):  # A starts inside this statement, at our row t
            n = min(len(lines) - t, len(a_lines))
            if before_b[t] == a.opening_balance and all(_same_row(a_lines[i], lines[t + i]) for i in range(n)):
                fits.append([(t + i, i) for i in range(n)])
        if not fits:
            continue
        longest = max(len(f) for f in fits)
        best = [f for f in fits if len(f) == longest]
        # two equally long alignments, or "no overlap" equally possible → never assume: the owner confirms
        certain = len(best) == 1 and not continues
        for bi, ai in best[0]:
            lk = db.get(StatementLineLink, a_lines[ai].id)
            if lk is not None and lines[bi].id not in out:
                out[lines[bi].id] = (lk, a_lines[ai], a, certain)
    return out, aligned


def _linked_elsewhere(db: Session, st: Statement, ln: StatementLine, skip: set | None = None):
    """Ordinal rule for statements WITHOUT running balances (C3, D-12): the n-th identical row here is the n-th
    identical row of the earlier statement; certain only on days strictly inside that statement's period, otherwise
    the owner confirms. Statements already compared by balance alignment are skipped."""
    olds = [
        row
        for row in db.execute(
            select(StatementLineLink, StatementLine, Statement)
            .join(StatementLine, StatementLine.id == StatementLineLink.statement_line_id)
            .join(Statement, Statement.id == StatementLine.statement_id)
            .where(StatementLine.fingerprint == ln.fingerprint, Statement.id != st.id, Statement.status != "rejected")
            .order_by(Statement.created_at, StatementLine.line_no)
        ).all()
        if not skip or row[2].id not in skip
    ]
    if not olds:
        return None
    mine = db.scalars(
        select(StatementLine.id)
        .where(
            StatementLine.statement_id == st.id,
            StatementLine.fingerprint == ln.fingerprint,
            StatementLine.state != "removed",
        )
        .order_by(StatementLine.line_no)
    ).all()
    ordinal = mine.index(ln.id) + 1 if ln.id in mine else 1
    by_stmt: dict[uuid.UUID, list] = {}
    for row in olds:
        by_stmt.setdefault(row[2].id, []).append(row)
    group = max(by_stmt.values(), key=len)
    if ordinal > len(group):
        return None
    lk, o, ost = group[ordinal - 1]
    certain = bool(ost.period_start and ost.period_end and ost.period_start < ln.txn_date < ost.period_end)
    return lk, o, ost, certain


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
        others = [db.get(StatementLine, lk.statement_line_id) for lk in links if lk.statement_id != st.id]
        if others and not any(same_transaction(ln, o) for o in others):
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


def propose(db: Session, st: Statement, ln: StatementLine, fa: FinancialAccount | None, alignment=None) -> dict:
    if fa is None:
        return {"action": None, "needs_decision": True, "why": "Choose which account this statement belongs to."}
    dup = None
    if alignment is not None:
        dups, aligned = alignment
        dup = dups.get(ln.id) or _linked_elsewhere(db, st, ln, skip=aligned)
    else:
        dup = _linked_elsewhere(db, st, ln)
    if dup:
        lk, other, ost, certain = dup
        ln.state = "duplicate"
        where = (
            f"the statement for {ost.period_start} – {ost.period_end} (page {other.page or '–'}, row {other.line_no})"
        )
        return {
            "action": "attach",
            "params": {"posting_id": str(lk.posting_id), "link_kind": "duplicate"},
            "needs_decision": not certain,
            "source": "duplicate",
            "why": f"Already imported from {where}. Kept as extra evidence; nothing new is posted."
            if certain
            else f"Looks already imported from {where}, but identical rows on that statement's first or last day "
            "can't be told apart without a printed balance. Confirm it's the same, or record it as separate.",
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
    if ln.direction == "debit" and (bnpl := _bnpl_instalment(db, ln)) is not None:
        return bnpl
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
        from finsight.spending.service import classify as classify_spend

        c = classify_spend(db, ln.description)
        if c["category_code"]:  # Phase 3: the owner's confirmed merchant rule (FR-TXN-04/05)
            return _p("spend", {"category_code": c["category_code"]}, "merchant_rule", c["why"])
        why = "Spending, not yet categorised."
        if c.get("suggested_category_code"):
            why += " " + c["why"]
        return _p("spend", {"category_code": "5599"}, "default", why)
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


BNPL_WINDOW_DAYS = 10


def _bnpl_instalment(db: Session, ln: StatementLine) -> dict | None:
    """AT-43 / FR-BNPL-04: a BNPL provider's row on a card or bank statement is a BNPL *repayment* — the purchase
    was recognised when the plan was recorded, so booking the row as spending would count it twice.
    - matches a due instalment of the same amount (±10 days) → propose settling that instalment from this account;
    - no matching plan → never defaulted to spending: flagged for the owner with the reason."""
    from finsight.bnpl.models import BnplInstalment, BnplPlan
    from finsight.spending import merchants

    known = merchants.known_for(ln.description)
    if known is None or known.kind != "bnpl_plan":
        return None
    rows = db.execute(
        select(BnplInstalment, BnplPlan)
        .join(BnplPlan, BnplPlan.id == BnplInstalment.plan_id)
        .where(
            BnplInstalment.status == "due",
            BnplInstalment.amount == ln.amount,
            BnplInstalment.due_date.between(
                ln.txn_date - timedelta(days=BNPL_WINDOW_DAYS), ln.txn_date + timedelta(days=BNPL_WINDOW_DAYS)
            ),
        )
        .order_by(BnplInstalment.due_date)
    ).all()
    rows = [(i, p) for i, p in rows if merchants.known_for(p.provider) in (None, known)] or rows
    if not rows:
        return {
            "action": None,
            "params": {},
            "needs_decision": True,
            "source": "bnpl",
            "why": f"Looks like a {known.display} repayment. If the purchase is already in Finsight as a BNPL plan, "
            "record it against that plan — booking it as spending would count the purchase twice.",
        }
    inst, plan = min(rows, key=lambda r: abs((r[0].due_date - ln.txn_date).days))
    return {
        "action": "bnpl_instalment",
        "params": {"instalment_id": str(inst.id)},
        "needs_decision": True,  # the owner confirms; equal amounts alone never force a match
        "source": "bnpl",
        "why": f"{plan.provider} instalment {inst.instalment_no} of RM{inst.amount} (due {inst.due_date}) paid from "
        "this account. It settles the BNPL plan — not new spending (the purchase was counted once, when recorded).",
    }
