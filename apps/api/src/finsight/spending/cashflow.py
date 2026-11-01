"""Actual cash flow (FR-CF-01..06). Read-only over the ledger.

Cash = the owner's liquid accounts (bank, cash, eWallet). Each journal's *net* movement on liquid accounts is one
flow, so a bank → eWallet reload nets to nothing and the later eWallet purchase counts once (FR-CF-03). Card
spending is not cash until the card bill is paid. Opening + flows = closing by construction; the printed statement
closing balances are compared separately and any difference is shown, never plugged (FR-CF-04)."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.commitments.models import CommitmentPaymentLink
from finsight.core.money import ZERO
from finsight.ledger.models import Journal, LedgerAccount, Posting
from finsight.reports import service as reports
from finsight.settings import service as settings

# journal kind → (flow key, label). Reversals are classified by the journal they reverse.
FLOWS: dict[str, tuple[str, str]] = {
    "salary_net": ("salary", "Salary"),
    "salary_deposit": ("salary", "Salary"),
    "income_other": ("other_income", "Other income"),
    "refund": ("refunds", "Refunds received"),
    "reimbursement_received": ("reimbursements", "Reimbursements received"),
    "money_received_unknown": ("pass_through_in", "Pass-through / unresolved money in"),
    "fund_return": ("pass_through_out", "Pass-through money returned"),
    "card_repayment": ("card_payments", "Card payments"),
    "loan_payment": ("loan_payments", "Loan & instalment payments"),
    "loan_payment_unallocated": ("loan_payments", "Loan & instalment payments"),
    "charge": ("bank_charges", "Bank & card charges"),
    "charge_reversal": ("bank_charges", "Bank & card charges"),
    "spend": ("purchases", "Purchases paid from bank / cash / eWallet"),
    "shared_purchase": ("purchases", "Purchases paid from bank / cash / eWallet"),
    "fund_spend": ("pass_through_out", "Paid from set-aside / pass-through money"),
    "opening_balance": ("opening_entries", "Opening balances entered in the period"),
    "opening": ("opening_entries", "Opening balances entered in the period"),
}
INFLOW_ORDER = ["salary", "other_income", "reimbursements", "pass_through_in", "refunds"]
OUTFLOW_ORDER = [
    "card_payments",
    "loan_payments",
    "bills_subscriptions",
    "purchases",
    "bank_charges",
    "pass_through_out",
]
LABELS = {v[0]: v[1] for v in FLOWS.values()} | {
    "bills_subscriptions": "Bills & subscriptions (linked commitments)",
    "other": "Other",
}


def resolve(db: Session, kind: str | None, anchor: str | None, today: date) -> tuple[str, date, date]:
    kind = kind or settings.get_setting(db, "reporting_period")
    a = anchor or today.strftime("%Y-%m")
    start, end = settings.resolve_period(db, kind, a)
    return kind, start, end


def _liquid_ledger_ids(db: Session) -> set:
    return {a.id for a in db.scalars(select(LedgerAccount).where(LedgerAccount.is_liquid.is_(True)))}


def _balance_liquid(db: Session, liquid: set, before: date | None = None, upto: date | None = None) -> Decimal:
    q = (
        select(Posting.amount)
        .join(Journal, Journal.id == Posting.journal_id)
        .where(Posting.ledger_account_id.in_(liquid), Posting.line_role != "fund_movement")
    )
    if before:
        q = q.where(Journal.effective_date < before)
    if upto:
        q = q.where(Journal.effective_date <= upto)
    return sum((Decimal(a) for (a,) in db.execute(q)), ZERO)


def _statement_checks(db: Session, start: date, end: date) -> list[dict]:
    """FR-CF-04: printed closing balance of each posted statement ending in the period vs Finsight's own balance."""
    from finsight.accounts.service import account_balance
    from finsight.imports.models import Statement

    out = []
    for st in db.scalars(
        select(Statement)
        .where(
            Statement.status == "posted",
            Statement.period_end.between(start, end),
            Statement.closing_balance.is_not(None),
        )
        .order_by(Statement.period_end)
    ):
        fa = db.get(FinancialAccount, st.financial_account_id)
        if fa is None or not fa.is_liquid:
            continue
        bal = account_balance(db, fa, st.period_end)
        out.append(
            {
                "account": fa.nickname,
                "period_end": st.period_end.isoformat(),
                "printed_closing": st.closing_balance,
                "finsight_balance": bal,
                "difference": bal - st.closing_balance,
                "status": "agrees" if bal == st.closing_balance else "differs",
            }
        )
    return out


def cash_flow(db: Session, start: date, end: date) -> dict:
    liquid = _liquid_ledger_ids(db)
    linked = {p for (p,) in db.execute(select(CommitmentPaymentLink.posting_id))}
    kinds = {j.id: j for j in db.scalars(select(Journal).where(Journal.effective_date.between(start, end)))}
    per_journal: dict = {}
    for p in db.scalars(select(Posting).where(Posting.journal_id.in_(kinds), Posting.ledger_account_id.in_(liquid))):
        if p.line_role == "fund_movement":
            continue
        e = per_journal.setdefault(p.journal_id, [ZERO, False])
        e[0] += p.amount
    for p in db.scalars(select(Posting).where(Posting.journal_id.in_(list(per_journal)), Posting.id.in_(linked))):
        per_journal[p.journal_id][1] = True
    flows: dict[str, Decimal] = {}
    transfers_cancelled = ZERO
    for jid, (net, is_bill) in per_journal.items():
        j = kinds[jid]
        base = j
        if j.kind == "reversal" and j.reverses_journal_id:
            base = reports_db_get(db, j.reverses_journal_id)
        if base.kind in ("transfer", "ewallet_reload") and net == ZERO:
            transfers_cancelled += 1  # count only; the money moved between your own accounts
            continue
        key = FLOWS.get(base.kind, ("other", "Other"))[0]
        if key == "purchases" and is_bill:
            key = "bills_subscriptions"
        if base.kind in ("transfer", "ewallet_reload"):
            key = "bank_charges"  # a transfer fee: the only net effect of such a movement
        flows[key] = flows.get(key, ZERO) + net
    opening = _balance_liquid(db, liquid, before=start)
    closing = _balance_liquid(db, liquid, upto=end)
    net_total = sum(flows.values(), ZERO)
    inflows = [{"key": k, "label": LABELS[k], "amount": flows[k]} for k in INFLOW_ORDER if flows.get(k, ZERO) != ZERO]
    outflows = [{"key": k, "label": LABELS[k], "amount": flows[k]} for k in OUTFLOW_ORDER if flows.get(k, ZERO) != ZERO]
    other = [
        {"key": k, "label": LABELS.get(k, k), "amount": v}
        for k, v in flows.items()
        if k not in INFLOW_ORDER + OUTFLOW_ORDER and v != ZERO
    ]
    pt_in, pt_out = flows.get("pass_through_in", ZERO), flows.get("pass_through_out", ZERO)
    return {
        "opening_balance": opening,
        "inflows": inflows,
        "outflows": outflows,
        "other": other,
        "net_cash_flow": net_total,
        "closing_balance": closing,
        "reconciles": opening + net_total == closing,
        "unexplained_difference": closing - (opening + net_total),
        "internal_transfers_cancelled": int(transfers_cancelled),
        "separate": {
            "reimbursements_received": flows.get("reimbursements", ZERO),
            "pass_through_in": pt_in,
            "pass_through_out": pt_out,
            "note": "Paybacks and pass-through money are not income and not your spending (FR-CF-05).",
        },
        "statement_checks": _statement_checks(db, start, end),
        "note": (
            "Cash flow of your bank, cash and eWallet accounts. Card spending appears here only when you pay the card."
        ),
    }


def reports_db_get(db: Session, jid):
    return db.get(Journal, jid)


def personal_economic(db: Session, start: date, end: date) -> dict:
    """FR-CF-06: what you earned and consumed, independent of when cash moved. Not bank cash flow."""
    pr = reports.period_report(db, start, end)
    inc = pr["income"]
    earned = inc["gross_known"] + inc["net_unverified"] + inc["other_income"]
    card_change = _card_liability_change(db, start, end)
    spending = pr["personal_spending_total"]
    result = earned - pr["statutory_total"] - spending - pr["financing_costs_total"]
    return {
        "earned_income": earned,
        "employer_contributions_excluded": inc["employer_noncash_excluded"],
        "statutory_deductions": pr["statutory_total"],
        "personally_funded_spending": spending,
        "financing_costs": pr["financing_costs_total"],
        "net_generation": result,
        "unreimbursed_advances": pr["reimbursements"]["outstanding"],
        "change_in_unfunded_card_spending": card_change,
        "note": "Your earnings and consumption for the period. This is not bank cash flow.",
    }


def _card_liability_change(db: Session, start: date, end: date) -> Decimal:
    ids = [
        a.ledger_account_id for a in db.scalars(select(FinancialAccount).where(FinancialAccount.kind == "credit_card"))
    ]
    if not ids:
        return ZERO
    v = sum(
        (
            Decimal(a)
            for (a,) in db.execute(
                select(Posting.amount)
                .join(Journal, Journal.id == Posting.journal_id)
                .where(Posting.ledger_account_id.in_(ids), Journal.effective_date.between(start, end))
            )
        ),
        ZERO,
    )
    return -v  # a liability grows when its ledger balance becomes more negative


def report(db: Session, kind: str | None, anchor: str | None, today: date) -> dict:
    k, start, end = resolve(db, kind, anchor, today)
    out = {
        "period": {"kind": k, "start": start.isoformat(), "end": end.isoformat()},
        "cash": cash_flow(db, start, end),
        "personal": personal_economic(db, start, end),
    }
    out["period"]["previous_end"] = (start - timedelta(days=1)).isoformat()
    return out
