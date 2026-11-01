"""Loan contract terms, disbursements, contractual schedules, Islamic figures and asset equity (FR-LOAN-01..13, 15, 18).

Rules kept here:
- Ledger liability = economic principal + accrued profit/interest due. Contractual obligation, unearned profit and
  ibra' are memo figures: they are never added to debt totals and never posted (BR-ISL-01/02).
- Lender-reported figures are compared with the ledger; a gap is shown, never plugged (BR-ISL-04, AQ-04).
- A loan's principal only falls by allocated principal (INV-12): payroll deductions land in 9200 until split.
- Proceeds are borrowing, not income; upfront deductions are a financing cost at disbursement (BR-LOAN-01).
- Property / ASB values are separate, labelled estimates; equity = value - secured debt; never spendable cash.
"""

import uuid
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import FinancialAccount
from finsight.accounts.service import get_account, latest_reported
from finsight.commitments.models import CommitmentOccurrence
from finsight.commitments.service import _add_months
from finsight.core.errors import Conflict, Unprocessable
from finsight.core.money import CENT, ZERO
from finsight.ledger import service as ledger
from finsight.loans import contracts
from finsight.loans import service as loans
from finsight.loans.models import (
    CONTRACT_TYPES,
    SALE_BASED,
    AssetValuation,
    ContractCommitment,
    LoanDisbursement,
    LoanIbra,
    LoanScheduleRow,
    LoanTerms,
)
from finsight.transactions import service as tx

TERM_FIELDS = (
    "lender",
    "lender_kind",
    "contract_type",
    "secured_by_account_id",
    "purchase_price",
    "approved_amount",
    "original_principal",
    "rate_pct",
    "rate_basis",
    "rate_kind",
    "reference_rate",
    "spread_pct",
    "tenure_months",
    "instalment_amount",
    "due_day",
    "first_due_date",
    "lock_in_until",
    "flexi",
    "payroll_deducted",
    "units_financed",
    "note",
)
TREATMENT = {
    "conventional": "Interest-bearing loan. Principal and interest are tracked from your statements.",
    "bba": "Sale-based (Bai' Bithaman Ajil). Selling price and ibra' are memo; the ledger tracks economic principal.",
    "murabahah": "Sale-based (Murabahah). Selling price and ibra' are memo; the ledger tracks economic principal.",
    "tawarruq": "Sale-based (Tawarruq). Selling price and ibra' are memo; the ledger tracks economic principal.",
    "musharakah_mutanaqisah": "Diminishing partnership: the bank's share is acquired over time and rental is paid. "
    "There is no 'selling price'; a different formula applies.",
    "ujrah": "Fee-based (ujrah). The fee is a financing cost, not principal.",
    "other": "Contract type not classified. Nothing is assumed about the selling price.",
}


def _loan(db: Session, loan_id: uuid.UUID) -> FinancialAccount:
    return loans._loan(db, loan_id)


def get_terms(db: Session, loan_id: uuid.UUID) -> LoanTerms | None:
    return db.get(LoanTerms, loan_id)


def set_terms(db: Session, loan_id: uuid.UUID, **fields) -> LoanTerms:
    loan = _loan(db, loan_id)
    unknown = set(fields) - set(TERM_FIELDS)
    if unknown:
        raise Unprocessable("terms_invalid", f"Unknown loan term: {sorted(unknown)[0]}.")
    t = db.get(LoanTerms, loan.id) or LoanTerms(
        financial_account_id=loan.id,
        lender_kind="bank",
        contract_type="conventional",
        rate_basis="reducing",
        rate_kind="fixed",
        flexi=False,
        payroll_deducted=False,
    )
    for k, v in fields.items():
        if v is not None or k in ("note",):
            setattr(t, k, v)
    if t.contract_type not in CONTRACT_TYPES:
        raise Unprocessable("contract_type_invalid", "Choose a contract type.")
    if loan.is_islamic and t.contract_type == "conventional":
        t.contract_type = "other"  # never assume a structure for an Islamic financing (BR-ISL-03)
    if not loan.is_islamic and t.contract_type != "conventional":
        raise Unprocessable("contract_type_mismatch", "Islamic contract types apply to Islamic financing only.")
    if t.secured_by_account_id:
        sec = get_account(db, t.secured_by_account_id)
        if sec.kind not in ("property", "investment", "other"):
            raise Unprocessable("secured_asset_invalid", "Choose a property or investment account for the security.")
    for k in ("purchase_price", "approved_amount", "original_principal", "instalment_amount"):
        if getattr(t, k) is not None and getattr(t, k) <= ZERO:
            raise Unprocessable("amount_invalid", "Amounts must be more than RM0.00.")
    if t.tenure_months is not None and t.tenure_months <= 0:
        raise Unprocessable("tenure_invalid", "Tenure must be a number of months.")
    db.add(t)
    db.flush()
    return t


# ------------------------------------------------------------------ disbursement (FR-LOAN-05, FR-LOAN-10/11)
def disbursed_total(db: Session, loan_id: uuid.UUID) -> Decimal:
    return sum(
        (d.principal for d in db.scalars(select(LoanDisbursement).where(LoanDisbursement.loan_account_id == loan_id))),
        ZERO,
    )


def disburse(
    db: Session,
    loan_id: uuid.UUID,
    *,
    on: date,
    principal: Decimal,
    to_account_id: uuid.UUID,
    upfront_fees: Decimal = ZERO,
    note: str | None = None,
) -> LoanDisbursement:
    """Money released by the lender. Liability rises by the full principal; the account (or the asset paid for, e.g. a
    property under construction) gets principal less upfront deductions; the deductions are a financing cost."""
    loan = _loan(db, loan_id)
    dst = get_account(db, to_account_id)
    if principal <= ZERO or upfront_fees < ZERO or upfront_fees >= principal:
        raise Unprocessable("amount_invalid", "Enter the amount released and any fees deducted upfront.")
    if dst.kind not in ("bank", "cash", "ewallet", "property", "investment", "other"):
        raise Unprocessable("disbursement_target_invalid", "Choose the account or asset the money went to.")
    t = db.get(LoanTerms, loan.id)
    if t and t.approved_amount and disbursed_total(db, loan.id) + principal > t.approved_amount:
        raise Unprocessable("exceeds_approved", f"That's more than the approved amount of RM{t.approved_amount}.")
    net = principal - upfront_fees
    lines = [
        ledger.Line(dst.ledger_account_id, net, "cash_movement" if dst.is_liquid else "accrual"),
        ledger.Line(loan.ledger_account_id, -principal, "accrual"),
    ]
    if upfront_fees > ZERO:
        lines.append(ledger.Line("5990", upfront_fees, "accrual"))
    ev, _ = tx.record_event(
        db,
        kind="loan_disbursement",
        on=on,
        description=f"{loan.nickname} disbursement",
        gross=principal,
        lines=lines,
        payment_account_id=dst.id,
        payload={"loan_account_id": str(loan.id), "upfront_fees": str(upfront_fees), "note": note},
    )
    d = LoanDisbursement(
        loan_account_id=loan.id,
        disbursed_on=on,
        principal=principal,
        upfront_fees=upfront_fees,
        net_proceeds=net,
        to_account_id=dst.id,
        event_id=ev.id,
    )
    db.add(d)
    db.flush()
    return d


def disbursement_status(db: Session, loan: FinancialAccount) -> dict:
    t = db.get(LoanTerms, loan.id)
    approved = t.approved_amount if t else None
    disb = disbursed_total(db, loan.id)
    return {
        "approved": approved,
        "disbursed": disb,
        "undisbursed": (approved - disb) if approved is not None else None,
        "progressive": bool(approved and disb < approved),
        "note": "Interest or profit is charged only on the amount disbursed so far (BR-HSE-01); record it as it is "
        "billed.",
    }


# ------------------------------------------------------------------ schedule
def _pmt(p: Decimal, monthly_rate: Decimal, n: int) -> Decimal:
    if monthly_rate == 0:
        return (p / n).quantize(CENT, rounding=ROUND_HALF_UP)
    f = (1 + monthly_rate) ** n
    return (p * monthly_rate * f / (f - 1)).quantize(CENT, rounding=ROUND_HALF_UP)


def compute_schedule(
    principal: Decimal,
    *,
    tenure: int,
    first_due: date,
    rate_pct: Decimal | None,
    basis: str = "reducing",
    instalment: Decimal | None = None,
) -> list[tuple[int, date, Decimal, Decimal]]:
    """(no, due, principal, interest) rows from the stated terms. Nothing is invented: a rate or an instalment
    amount must be given."""
    if principal <= ZERO or tenure <= 0:
        raise Unprocessable("terms_incomplete", "Enter the amount and tenure first.")
    rows: list[tuple[int, date, Decimal, Decimal]] = []
    if basis == "flat":
        if rate_pct is None and instalment is None:
            raise Unprocessable("terms_incomplete", "Enter the flat rate or the monthly instalment.")
        total_interest = (
            (principal * rate_pct / 100 * Decimal(tenure) / 12).quantize(CENT, rounding=ROUND_HALF_UP)
            if rate_pct is not None
            else instalment * tenure - principal
        )
        if total_interest < ZERO:
            raise Unprocessable("terms_inconsistent", "The instalments add up to less than the amount borrowed.")
        ps = _even(principal, tenure)
        is_ = _even(total_interest, tenure)
        return [(i + 1, _add_months(first_due, i, first_due.day), ps[i], is_[i]) for i in range(tenure)]
    if rate_pct is None and instalment is None:
        raise Unprocessable("terms_incomplete", "Enter the interest/profit rate or the monthly instalment.")
    r = (rate_pct or ZERO) / 1200
    if rate_pct is None:  # instalment given, no rate: spread the implied cost evenly (flat-style, labelled computed)
        return compute_schedule(
            principal, tenure=tenure, first_due=first_due, rate_pct=None, basis="flat", instalment=instalment
        )
    pay = instalment or _pmt(principal, r, tenure)
    bal = principal
    for i in range(tenure):
        interest = (bal * r).quantize(CENT, rounding=ROUND_HALF_UP)
        prin = bal if i == tenure - 1 else min(bal, pay - interest)
        if prin < ZERO:
            raise Unprocessable("terms_inconsistent", "The instalment doesn't cover the interest.")
        rows.append((i + 1, _add_months(first_due, i, first_due.day), prin, interest))
        bal -= prin
    return rows


def _even(total: Decimal, n: int) -> list[Decimal]:
    base = (total / n).quantize(CENT, rounding=ROUND_DOWN)
    parts = [base] * n
    parts[-1] = total - base * (n - 1)
    return parts


def build_schedule(db: Session, loan_id: uuid.UUID, *, principal: Decimal | None = None) -> list[LoanScheduleRow]:
    """Computed schedule from stored terms; replaces earlier computed rows but never a lender's own schedule."""
    loan = _loan(db, loan_id)
    t = db.get(LoanTerms, loan.id)
    if t is None or not t.tenure_months or not t.first_due_date:
        raise Unprocessable("terms_incomplete", "Enter the tenure and first due date first.")
    if db.scalar(
        select(LoanScheduleRow.id).where(
            LoanScheduleRow.loan_account_id == loan.id, LoanScheduleRow.source != "computed"
        )
    ):
        raise Conflict("schedule_from_lender", "This loan already has the lender's own schedule. Remove it first.")
    base = (
        principal or t.original_principal or disbursed_total(db, loan.id) or -ledger.balance(db, loan.ledger_account_id)
    )
    rows = compute_schedule(
        base,
        tenure=t.tenure_months,
        first_due=t.first_due_date,
        rate_pct=t.rate_pct,
        basis=t.rate_basis,
        instalment=t.instalment_amount,
    )
    _replace_rows(db, loan.id, [(n, d, p, i, ZERO) for n, d, p, i in rows], "computed")
    return schedule_rows(db, loan.id)


def _replace_rows(db: Session, loan_id: uuid.UUID, rows: list[tuple], source: str) -> None:
    for r in db.scalars(select(LoanScheduleRow).where(LoanScheduleRow.loan_account_id == loan_id)):
        db.delete(r)
    db.flush()
    for n, d, p, i, f in rows:
        db.add(
            LoanScheduleRow(
                loan_account_id=loan_id, instalment_no=n, due_date=d, principal=p, interest=i, fee=f, source=source
            )
        )
    db.flush()
    sync_commitment(db, loan_id)


def set_lender_schedule(
    db: Session, loan_id: uuid.UUID, rows: list[dict], source: str = "lender"
) -> list[LoanScheduleRow]:
    """The lender's own schedule (or one typed in by hand) replaces any computed schedule."""
    _loan(db, loan_id)
    if not rows:
        raise Unprocessable("schedule_empty", "Add at least one instalment.")
    out = []
    for n, r in enumerate(sorted(rows, key=lambda x: x["due_date"]), start=1):
        out.append((n, r["due_date"], r["principal"], r.get("interest", ZERO), r.get("fee", ZERO)))
    _replace_rows(db, loan_id, out, source)
    return schedule_rows(db, loan_id)


def schedule_rows(db: Session, loan_id: uuid.UUID) -> list[LoanScheduleRow]:
    return list(
        db.scalars(
            select(LoanScheduleRow)
            .where(LoanScheduleRow.loan_account_id == loan_id)
            .order_by(LoanScheduleRow.instalment_no)
        )
    )


def sync_commitment(db: Session, loan_id: uuid.UUID):
    """FR-COM-19: the contractual schedule becomes commitment occurrences (planning only, INV-10)."""
    loan = db.get(FinancialAccount, loan_id)
    t = db.get(LoanTerms, loan_id)
    rows = schedule_rows(db, loan_id)
    kind = "bank_financing"
    path = "direct_cash"
    if t and t.payroll_deducted:
        kind, path = "payroll_deduction", "payroll_deduction"
    elif t and t.lender_kind in ("non_bank", "family", "employer"):
        kind = "non_bank_financing"
    return contracts.sync_commitment(
        db,
        source_kind="loan",
        source_id=loan_id,
        kind=kind,
        label=f"{loan.nickname} repayment",
        settlement_path=path,
        rows=[(r.instalment_no, r.due_date, r.principal + r.interest + r.fee) for r in rows],
        financing_account_id=loan_id,
    )


def effective_annual_rate(net_proceeds: Decimal, payments: list[Decimal]) -> Decimal | None:
    """Annualised effective cost (monthly rate x 12) so that the instalments repay the net proceeds. An Estimate."""
    if net_proceeds <= ZERO or not payments or sum(payments, ZERO) <= net_proceeds:
        return None
    lo, hi = Decimal("0"), Decimal("1")
    for _ in range(80):
        mid = (lo + hi) / 2
        pv = sum((p / (1 + mid) ** (k + 1) for k, p in enumerate(payments)), ZERO)
        if pv > net_proceeds:
            lo = mid
        else:
            hi = mid
    return ((lo + hi) / 2 * 12 * 100).quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ Islamic five figures (FR-LOAN-13)
def add_ibra(db: Session, loan_id: uuid.UUID, *, kind: str, amount: Decimal, as_of: date) -> LoanIbra:
    loan = _loan(db, loan_id)
    if not loan.is_islamic:
        raise Unprocessable("not_islamic", "Ibra' applies to Islamic financing only.")
    if amount < ZERO:
        raise Unprocessable("amount_invalid", "Ibra' can't be negative.")
    r = LoanIbra(loan_account_id=loan.id, kind=kind, amount=amount, as_of=as_of)
    db.add(r)
    db.flush()
    return r


def _latest_ibra(db: Session, loan_id: uuid.UUID, kind: str) -> LoanIbra | None:
    return db.scalar(
        select(LoanIbra)
        .where(LoanIbra.loan_account_id == loan_id, LoanIbra.kind == kind)
        .order_by(LoanIbra.as_of.desc(), LoanIbra.created_at.desc())
        .limit(1)
    )


def islamic_figures(db: Session, loan: FinancialAccount) -> dict:
    principal = -ledger.balance(db, loan.ledger_account_id)
    accrued = -ledger.balance(db, loan.accrued_account_id) if loan.accrued_account_id else ZERO
    ledger_liability = principal + accrued
    t = db.get(LoanTerms, loan.id)
    contractual = latest_reported(db, loan.id, "contractual_obligation")
    quote = latest_reported(db, loan.id, "settlement_quote")
    monthly = _latest_ibra(db, loan.id, "monthly")
    settle = _latest_ibra(db, loan.id, "settlement")
    unearned = (contractual.amount - principal - accrued) if contractual else None
    gap = None
    if quote is not None:
        diff = quote.amount - ledger_liability
        gap = {
            "lender_settlement": quote.amount,
            "as_of": quote.as_of.isoformat(),
            "finsight_liability": ledger_liability,
            "difference": diff,
            "explained_by_ibra": settle.amount if settle else None,
            "unexplained": (diff + settle.amount) if settle else diff,
            "note": "Shown for you to review. Finsight never adjusts the ledger to match a lender quote.",
        }
    ctype = t.contract_type if t else "other"
    return {
        "contract_type": ctype,
        "treatment": TREATMENT.get(ctype, TREATMENT["other"]),
        "sale_based": ctype in SALE_BASED,
        "economic_principal": principal,
        "accrued_profit_due": accrued,
        "ledger_liability": ledger_liability,
        "contractual_obligation": {"amount": contractual.amount, "as_of": contractual.as_of.isoformat()}
        if contractual
        else None,
        "unearned_profit": unearned,
        "ibra_monthly": {"amount": monthly.amount, "as_of": monthly.as_of.isoformat()} if monthly else None,
        "ibra_settlement": {"amount": settle.amount, "as_of": settle.as_of.isoformat()} if settle else None,
        "lender_settlement": {"amount": quote.amount, "as_of": quote.as_of.isoformat()} if quote else None,
        "gap_vs_lender_settlement": gap,
        "memo_only": ["contractual_obligation", "unearned_profit", "ibra_monthly", "ibra_settlement"],
        "note": "The ledger liability is economic principal plus profit due and unpaid. The other figures are memo and "
        "are never added to your debt total.",
    }


# ------------------------------------------------------------------ assets and equity (FR-LOAN-07, FR-LOAN-09)
def add_valuation(
    db: Session,
    asset_account_id: uuid.UUID,
    *,
    value: Decimal,
    as_of: date,
    basis: str = "estimate",
    note: str | None = None,
) -> AssetValuation:
    a = get_account(db, asset_account_id)
    if a.kind not in ("property", "investment", "other"):
        raise Unprocessable("asset_invalid", "Values are recorded for property or investment accounts.")
    if value < ZERO:
        raise Unprocessable("amount_invalid", "A value can't be negative.")
    v = AssetValuation(financial_account_id=a.id, value=value, as_of=as_of, basis=basis, note=note)
    db.add(v)
    db.flush()
    return v


def asset_value(db: Session, asset: FinancialAccount) -> dict:
    v = db.scalar(
        select(AssetValuation)
        .where(AssetValuation.financial_account_id == asset.id)
        .order_by(AssetValuation.as_of.desc(), AssetValuation.created_at.desc())
        .limit(1)
    )
    if v is not None:
        return {
            "value": v.value,
            "as_of": v.as_of.isoformat(),
            "label": "Estimate" if v.basis == "estimate" else "Statement",
        }
    led = ledger.balance(db, asset.ledger_account_id)
    return {"value": led, "as_of": None, "label": "Recorded cost / balance (no valuation entered)"}


def secured_debt(db: Session, asset_id: uuid.UUID) -> Decimal:
    total = ZERO
    for t in db.scalars(select(LoanTerms).where(LoanTerms.secured_by_account_id == asset_id)):
        loan = db.get(FinancialAccount, t.financial_account_id)
        total += -ledger.balance(db, loan.ledger_account_id)
        if loan.accrued_account_id:
            total += -ledger.balance(db, loan.accrued_account_id)
    return total


def equity(db: Session, loan: FinancialAccount) -> dict | None:
    t = db.get(LoanTerms, loan.id)
    if not t or not t.secured_by_account_id:
        return None
    asset = db.get(FinancialAccount, t.secured_by_account_id)
    val = asset_value(db, asset)
    debt = secured_debt(db, asset.id)
    return {
        "asset_id": str(asset.id),
        "asset": asset.nickname,
        "asset_kind": asset.kind,
        "value": val["value"],
        "value_as_of": val["as_of"],
        "value_label": val["label"],
        "secured_debt": debt,
        "equity": val["value"] - debt,
        "equity_label": "Estimate" if val["label"] == "Estimate" else "Based on recorded balance",
        "note": "Equity is value minus the debt secured on it. It is not cash and can't be spent.",
    }


def asb_distribution(
    db: Session, asb_account_id: uuid.UUID, *, on: date, amount: Decimal, paid_to_account_id: uuid.UUID | None = None
):
    """BR-ASB-02: a reinvested distribution raises the ASB asset and investment income with NO cash movement. A
    distribution paid out arrives in the chosen bank account instead."""
    asb = get_account(db, asb_account_id)
    if asb.kind != "investment":
        raise Unprocessable("not_investment", "Choose the ASB (investment) account.")
    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Amount must be more than RM0.00.")
    if paid_to_account_id:
        dst = get_account(db, paid_to_account_id)
        if not dst.is_liquid:
            raise Unprocessable("account_invalid", "Distributions are paid into a bank, cash or eWallet account.")
        lines = [ledger.Line(dst.ledger_account_id, amount, "cash_movement"), ledger.Line("4320", -amount, "accrual")]
    else:
        lines = [ledger.Line(asb.ledger_account_id, amount, "accrual"), ledger.Line("4320", -amount, "accrual")]
    return tx.record_event(
        db,
        kind="asb_distribution",
        on=on,
        description=f"{asb.nickname} distribution" + ("" if paid_to_account_id else " (reinvested)"),
        gross=amount,
        lines=lines,
        payment_account_id=asb.id,
    )


# ------------------------------------------------------------------ views
def loan_detail(db: Session, loan: FinancialAccount, today: date) -> dict:
    base = loans.loan_view(db, loan)
    t = db.get(LoanTerms, loan.id)
    rows = schedule_rows(db, loan.id)
    future = [r for r in rows if r.due_date >= today]
    paid_up_to = None
    c = contracts.commitment_for(db, "loan", loan.id)
    next_due = None
    if c:
        occ = db.scalar(
            select(CommitmentOccurrence)
            .where(
                CommitmentOccurrence.commitment_id == c.id,
                CommitmentOccurrence.status.in_(("expected", "partially_paid", "overdue")),
            )
            .order_by(CommitmentOccurrence.due_date)
            .limit(1)
        )
        if occ:
            next_due = {"date": occ.due_date.isoformat(), "amount": occ.expected_amount, "status": occ.status}
    ds = list(db.scalars(select(LoanDisbursement).where(LoanDisbursement.loan_account_id == loan.id)))
    cost = None
    if ds:
        net = sum((d.net_proceeds for d in ds), ZERO)
        fees = sum((d.upfront_fees for d in ds), ZERO)
        pays = [r.principal + r.interest + r.fee for r in rows]
        cost = {
            "principal": sum((d.principal for d in ds), ZERO),
            "cash_received": net,
            "upfront_deductions": fees,
            "total_obligation": sum(pays, ZERO) if pays else None,
            "total_financing_cost": (sum(pays, ZERO) - net) if pays else fees,
            "effective_annual_rate": effective_annual_rate(net, pays) if pays else None,
            "label": "Estimate" if pays else None,
            "note": "Loan proceeds are borrowing, not income. Fees taken upfront are a financing cost.",
        }
    return {
        **base,
        "terms": {k: getattr(t, k) for k in TERM_FIELDS} if t else None,
        "cost": cost,
        "disbursement": disbursement_status(db, loan),
        "schedule": {
            "source": rows[0].source if rows else None,
            "rows": len(rows),
            "future_interest_estimate": sum((r.interest for r in future), ZERO),
            "next_due": next_due,
            "last_due_date": rows[-1].due_date.isoformat() if rows else None,
            "note": "A schedule computed from your stated terms is an estimate. The lender's own schedule wins."
            if rows and rows[0].source == "computed"
            else None,
        },
        "equity": equity(db, loan),
        "islamic": islamic_figures(db, loan) if loan.is_islamic else None,
        "paid_up_to": paid_up_to,
    }


def _unpaid_occurrences(db: Session, today: date):
    q = (
        select(CommitmentOccurrence, ContractCommitment)
        .join(ContractCommitment, ContractCommitment.commitment_id == CommitmentOccurrence.commitment_id)
        .where(
            ContractCommitment.source_kind == "loan",
            CommitmentOccurrence.status.in_(("expected", "partially_paid", "overdue")),
        )
    )
    return list(db.execute(q))


def dashboard(db: Session, today: date) -> dict:
    """FR-LOAN-03. Contractual obligation, unearned profit and ibra' are never part of these totals."""
    loans_ = list(
        db.scalars(
            select(FinancialAccount).where(FinancialAccount.kind == "loan", FinancialAccount.archived.is_(False))
        )
    )
    total_principal = total_accrued = awaiting = ZERO
    by_type: dict[str, Decimal] = {}
    by_lender: dict[str, Decimal] = {"bank": ZERO, "non_bank": ZERO}
    by_security: dict[str, Decimal] = {"secured": ZERO, "unsecured": ZERO}
    short = long_ = ZERO
    future_interest = ZERO
    maturities = []
    for loan in loans_:
        p = -ledger.balance(db, loan.ledger_account_id)
        a = -ledger.balance(db, loan.accrued_account_id) if loan.accrued_account_id else ZERO
        total_principal += p
        total_accrued += a
        awaiting += loans.awaiting(db, loan)
        owed = p + a
        by_type[loan.loan_type or "other"] = by_type.get(loan.loan_type or "other", ZERO) + owed
        t = db.get(LoanTerms, loan.id)
        by_lender["bank" if not t or t.lender_kind == "bank" else "non_bank"] += owed
        by_security["secured" if t and t.secured_by_account_id else "unsecured"] += owed
        rows = [r for r in schedule_rows(db, loan.id) if r.due_date >= today]
        if rows:
            horizon = today + timedelta(days=365)
            st = sum((r.principal for r in rows if r.due_date <= horizon), ZERO)
            short += min(st, p)
            long_ += max(ZERO, p - st)
            future_interest += sum((r.interest for r in rows), ZERO)
            maturities.append({"loan": loan.nickname, "date": rows[-1].due_date.isoformat()})
        else:
            long_ += p
    due7 = due30 = overdue = servicing = ZERO
    overdue_items = []
    for occ, _ in _unpaid_occurrences(db, today):
        amt = occ.expected_amount or ZERO
        if occ.due_date < today:
            overdue += amt
            overdue_items.append({"due_date": occ.due_date.isoformat(), "amount": amt})
        else:
            if occ.due_date <= today + timedelta(days=7):
                due7 += amt
            if occ.due_date <= today + timedelta(days=30):
                due30 += amt
            if occ.due_date <= today + timedelta(days=31):
                servicing += amt
    return {
        "as_of": today.isoformat(),
        "total_outstanding": total_principal + total_accrued,
        "principal": total_principal,
        "accrued_due": total_accrued,
        "awaiting_allocation": awaiting,
        "provisional": awaiting != ZERO,
        "monthly_servicing": servicing,
        "future_interest_estimate": {"amount": future_interest, "label": "Estimate (from contract schedules)"},
        "due_7_days": due7,
        "due_30_days": due30,
        "overdue": overdue,
        "overdue_items": overdue_items,
        "maturities": sorted(maturities, key=lambda m: m["date"]),
        "by_type": by_type,
        "bank_vs_non_bank": by_lender,
        "secured_vs_unsecured": by_security,
        "short_vs_long_term": {"within_12_months": short, "after_12_months": long_},
        "excludes": "Contractual obligation, unearned profit and ibra' are memo figures and are not in these totals.",
    }
