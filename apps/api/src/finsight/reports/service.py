"""Read-only report definitions (accounting-model §3.1 and §6). Every figure is computed here, never in the UI."""

from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.core.money import ZERO
from finsight.ledger.models import Fund, Journal, LedgerAccount, Posting
from finsight.transactions.models import EventPortion, TransactionEvent
from finsight.transactions.service import settled_amount

PURCHASE_EVENTS = ("spend", "shared_purchase", "fund_spend")


def _accounts(db: Session) -> dict:
    return {a.id: a for a in db.scalars(select(LedgerAccount))}


def _sum(db: Session, *where) -> Decimal:
    v = db.scalar(select(func.coalesce(func.sum(Posting.amount), 0)).join(Journal).join(LedgerAccount).where(*where))
    return Decimal(v or 0).quantize(Decimal("0.01"))


def position(db: Session, as_of: date) -> dict:
    """My Money (FR-PASS-11 net worth rules)."""
    acc = _accounts(db)
    rows = db.execute(
        select(Posting.ledger_account_id, Posting.fund_id, func.sum(Posting.amount))
        .join(Journal)
        .where(Journal.effective_date <= as_of)
        .group_by(Posting.ledger_account_id, Posting.fund_id)
    )
    funds = {f.id: f for f in db.scalars(select(Fund))}
    cash = free = ZERO
    set_aside = {"owned_earmarks": ZERO, "held_for_others": ZERO, "unresolved": ZERO}
    by_class = {"asset": ZERO, "liability": ZERO, "suspense_unresolved": ZERO, "suspense_allocation": ZERO}
    receivable = epf = card = debts = holding = ZERO
    for acc_id, fund_id, amt in rows:
        a = acc[acc_id]
        amt = Decimal(amt)
        if a.cls == "asset":
            by_class["asset"] += amt
        elif a.cls == "liability":
            by_class["liability"] += -amt
        if a.report_group in ("suspense_unresolved", "suspense_allocation"):
            by_class[a.report_group] += amt
        if a.is_liquid:
            cash += amt
            if fund_id is None:
                free += amt
            else:
                k = funds[fund_id].kind
                key = {
                    "owned_earmark": "owned_earmarks",
                    "held_for_others": "held_for_others",
                    "unresolved": "unresolved",
                    "reserved": "owned_earmarks",
                }[k]
                set_aside[key] += amt
        if a.report_group == "receivable":
            receivable += amt
        if a.code == "1410":
            epf += amt
        if a.report_group == "card":
            card += -amt
        if a.cls == "liability":
            if a.report_group == "held_for_others":
                holding += -amt
            else:
                debts += -amt
    y = -by_class["suspense_unresolved"]  # unresolved receipts (credit balance)
    z = by_class["suspense_allocation"]  # loan payments awaiting split (debit balance)
    nw = by_class["asset"] - by_class["liability"]
    est = estimated_assets(db)
    from finsight.income.service import epf_status

    st = epf_status(db)
    return {
        "as_of": as_of.isoformat(),
        "cash_and_bank": cash,
        "spendable_cash": free,
        "set_aside": set_aside,
        "card_outstanding": card,
        "debts": debts,
        "holding_for_others": holding,
        "someone_owes_me": receivable,
        "retirement_epf": {"amount": epf, "verified": st["verified"], "verified_as_of": st["verified_as_of"]},
        "total_assets": by_class["asset"],
        "total_liabilities": by_class["liability"],
        "net_worth": {
            "amount": nw,
            "provisional": y != ZERO or z != ZERO,
            "unresolved_amount": y,
            "awaiting_allocation_amount": z,
            "range": [nw - y, nw + z],
        },
        # FR-LOAN-07/09: property / ASB at the owner's estimated value — a separate, labelled figure. The ledger
        # (recorded) net worth above is unchanged; estimates are never cash and never spendable.
        "estimated_assets": est,
        "net_worth_with_estimates": {
            "amount": nw + sum((a["estimate_minus_recorded"] for a in est), ZERO),
            "label": "Estimate",
            "oldest_valuation": min(a["value_as_of"] for a in est),
        }
        if est
        else None,
        "explain": {
            "spendable_cash": "Bank, cash and eWallet balances excluding money set aside, held for others or "
            "with unresolved ownership.",
            "net_worth": "Everything you own minus everything you owe. Provisional while ownership of some money is "
            "unresolved (lower bound assumes it isn't yours) or a loan payment awaits its split "
            "(upper bound assumes it was all principal).",
            "net_worth_with_estimates": "Net worth with property and ASB at your own estimated values instead of "
            "their recorded cost. An estimate, not cash: equity is value minus the debt secured on it.",
        },
    }


def estimated_assets(db: Session) -> list[dict]:
    """Property / investment (ASB) accounts with an owner-entered *estimate*: value, recorded figure, the debt secured
    on them and the resulting equity (FR-LOAN-07/09). Accounts without an estimate are not included."""
    from finsight.ledger import service as ledger
    from finsight.loans.terms import asset_value, secured_debt

    out = []
    for fa in db.scalars(
        select(FinancialAccount).where(
            FinancialAccount.kind.in_(("property", "investment")), FinancialAccount.archived.is_(False)
        )
    ):
        v = asset_value(db, fa)
        if v["label"] != "Estimate":
            continue
        recorded = ledger.balance(db, fa.ledger_account_id)
        debt = secured_debt(db, fa.id)
        out.append(
            {
                "account_id": str(fa.id),
                "asset": fa.nickname,
                "kind": fa.kind,
                "recorded": recorded,
                "estimated_value": v["value"],
                "value_as_of": v["as_of"],
                "estimate_minus_recorded": v["value"] - recorded,
                "secured_debt": debt,
                "equity": v["value"] - debt,
                "label": "Estimate",
            }
        )
    return out


def period_report(db: Session, start: date, end: date) -> dict:
    acc = _accounts(db)
    rows = db.execute(
        select(Posting, Journal).join(Journal).where(Journal.effective_date >= start, Journal.effective_date <= end)
    )
    by_cat: dict[str, Decimal] = {}
    personal = statutory = financing = ZERO
    gross_earnings = unverified = employer_noncash = other_income = ZERO
    cash_in = cash_out = ZERO
    debt_service = ZERO
    per_journal: dict = {}
    for p, j in rows:
        a = acc[p.ledger_account_id]
        per_journal.setdefault(j.id, (j, []))[1].append((p, a))
        if a.cls == "expense":
            if a.report_group == "spending":
                personal += p.amount
                by_cat[a.code] = by_cat.get(a.code, ZERO) + p.amount
            elif a.report_group == "statutory":
                statutory += p.amount
            elif a.report_group == "financing":
                financing += p.amount
        elif a.cls == "income":
            if a.report_group == "salary":
                gross_earnings += -p.amount
            elif a.report_group == "salary_unverified":
                unverified += -p.amount
            elif a.report_group == "employer_noncash":
                employer_noncash += -p.amount
            else:
                other_income += -p.amount
    debt_kinds = ("card_repayment", "loan_payment", "loan_payment_unallocated", "bnpl_instalment")
    for j, lines in per_journal.values():
        # consolidated cash flow (FR-CF-03): own-account transfers net to zero inside a journal, so only the
        # journal's net movement on liquid accounts counts (a transfer fee still shows as cash out)
        net = sum((p.amount for p, a in lines if a.is_liquid and p.line_role == "cash_movement"), ZERO)
        kind = j.kind
        if j.kind == "reversal":  # a reversal cancels the original's flow instead of adding the opposite flow
            kind = db.get(Journal, j.reverses_journal_id).kind
            if net > 0:
                cash_out -= net
            else:
                cash_in -= -net
        elif net > 0:
            cash_in += net
        else:
            cash_out += -net
        if kind in debt_kinds:
            debt_service += -sum((p.amount for p, a in lines if a.is_liquid and p.line_role == "cash_movement"), ZERO)
    take_home = sum(
        (
            ev.gross_amount
            for ev in db.scalars(
                select(TransactionEvent).where(
                    TransactionEvent.kind == "salary",
                    TransactionEvent.effective_date >= start,
                    TransactionEvent.effective_date <= end,
                )
            )
            if not _is_reversed(db, ev.id)
        ),
        ZERO,
    )
    # gross merchant spending from events (CR-006), never from expense postings
    gross_total = ZERO
    by_merchant: dict[str, Decimal] = {}
    by_instrument: dict[str, Decimal] = {}
    names = {}
    from finsight.accounts.models import Counterparty
    from finsight.relationships.service import excluded_event_ids

    not_spending = excluded_event_ids(db)  # FR-MATCH-10: confirmed own-account movements are never spending

    for ev in db.scalars(
        select(TransactionEvent).where(
            TransactionEvent.kind.in_(PURCHASE_EVENTS),
            TransactionEvent.effective_date >= start,
            TransactionEvent.effective_date <= end,
        )
    ):
        if _is_reversed(db, ev.id) or ev.id in not_spending:
            continue
        gross_total += ev.gross_amount
        if ev.merchant_counterparty_id:
            if ev.merchant_counterparty_id not in names:
                names[ev.merchant_counterparty_id] = db.get(Counterparty, ev.merchant_counterparty_id).name
            k = names[ev.merchant_counterparty_id]
        else:
            k = ev.description
        by_merchant[k] = by_merchant.get(k, ZERO) + ev.gross_amount
        if ev.payment_account_id:
            nick = db.get(FinancialAccount, ev.payment_account_id).nickname
            by_instrument[nick] = by_instrument.get(nick, ZERO) + ev.gross_amount
    reimb = reimbursements(db, start, end)
    return {
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "income": {
            "gross_known": gross_earnings,
            "net_unverified": unverified,
            "take_home": take_home,
            "other_income": other_income,
            "employer_noncash_excluded": employer_noncash,
        },
        "personal_spending_total": personal,
        "personal_spending_by_category": sorted(
            [
                {"code": c, "name": next(a.name for a in acc.values() if a.code == c), "amount": v}
                for c, v in by_cat.items()
                if v != ZERO
            ],
            key=lambda x: -x["amount"],
        ),
        "gross_merchant_spending": {
            "total": gross_total,
            "by_merchant": sorted(
                [{"name": k, "amount": v} for k, v in by_merchant.items()], key=lambda x: -x["amount"]
            ),
            "by_instrument": [{"name": k, "amount": v} for k, v in by_instrument.items()],
        },
        "reimbursements": reimb,
        "statutory_total": statutory,
        "financing_costs_total": financing,
        "debt_service_total": debt_service,
        "bank_cash_in": cash_in,
        "bank_cash_out": cash_out,
    }


def _is_reversed(db: Session, event_id) -> bool:
    from finsight.transactions.models import EventJournalLink

    return (
        db.scalar(
            select(EventJournalLink.journal_id)
            .where(EventJournalLink.event_id == event_id, EventJournalLink.role == "reversal")
            .limit(1)
        )
        is not None
    )


def reimbursements(db: Session, start: date | None = None, end: date | None = None) -> dict:
    q = select(EventPortion, TransactionEvent).join(TransactionEvent).where(EventPortion.portion == "reimbursable")
    if start:
        q = q.where(and_(TransactionEvent.effective_date >= start, TransactionEvent.effective_date <= end))
    reimbursable = settled = ZERO
    for p, ev in db.execute(q):
        if _is_reversed(db, ev.id):
            continue
        reimbursable += p.amount
        settled += settled_amount(db, p.id)
    return {"reimbursable": reimbursable, "reimbursed": settled, "outstanding": reimbursable - settled}


def people_owing(db: Session) -> list[dict]:
    from finsight.accounts.models import Counterparty

    out: dict = {}
    for p, ev in db.execute(
        select(EventPortion, TransactionEvent)
        .join(TransactionEvent)
        .where(EventPortion.portion == "reimbursable")
        .order_by(TransactionEvent.effective_date)
    ):
        if _is_reversed(db, ev.id):
            continue
        paid = settled_amount(db, p.id)
        person = out.setdefault(
            p.counterparty_id,
            {
                "counterparty_id": str(p.counterparty_id),
                "name": db.get(Counterparty, p.counterparty_id).name,
                "outstanding": ZERO,
                "items": [],
            },
        )
        merchant = db.get(Counterparty, ev.merchant_counterparty_id).name if ev.merchant_counterparty_id else None
        person["items"].append(
            {
                "portion_id": str(p.id),
                "event_id": str(ev.id),
                "date": ev.effective_date.isoformat(),
                "merchant": merchant or ev.description,
                "total_paid": ev.gross_amount,
                "share": p.amount,
                "paid_back": paid,
                "still_owed": p.amount - paid,
            }
        )
        person["outstanding"] += p.amount - paid
    return sorted(out.values(), key=lambda x: -x["outstanding"])
