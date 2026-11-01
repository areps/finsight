"""Card instalment plans (FR-INST-01..05, FR-CC-12, FR-CC-14).

Accounting (accounting-model §5, BR-CC-09):
- EPP / IPP: the purchase is already on the card, so the plan posts NOTHING (purchase recognised once, INV-03).
  `record_purchase` records the purchase on the card in the same step when it has not been entered yet.
- Cash instalment: bank +principal, card liability +principal (borrowing, not income).
- Balance transfer: the source card's liability moves to this card (no spending). Fee = card fee.
- ABC: the existing card liability becomes a term loan inside the card limit: no journal, no expense.
- Billing an instalment never posts: the instalment is already inside the card liability and the statement payable.
  Interest and fees on a plan are posted only when the owner says so (`post_charges`), once per instalment.
"""

import re
import uuid
from datetime import date
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import CreditCardProfile, FinancialAccount
from finsight.accounts.service import get_account
from finsight.cards.models import CardCycle
from finsight.commitments.models import CommitmentOccurrence
from finsight.commitments.service import _add_months
from finsight.core.errors import Conflict, NotFound, Unprocessable
from finsight.core.money import CENT, ZERO
from finsight.instalments.models import PLAN_KINDS, InstalmentPlan, InstalmentScheduleRow
from finsight.ledger import service as ledger
from finsight.loans import contracts
from finsight.transactions import service as tx
from finsight.transactions.models import TransactionEvent

STATUTORY_KINDS = ("epp", "ipp", "bt", "abc")  # BNM PD para 13.1(b)/(c): counted in the minimum repayment
MAX_TENURE = 120


def _card(db: Session, card_id: uuid.UUID) -> FinancialAccount:
    c = get_account(db, card_id)
    if c.kind != "credit_card":
        raise Unprocessable("not_card", "Choose a credit card.")
    return c


def get_plan(db: Session, plan_id: uuid.UUID) -> InstalmentPlan:
    p = db.get(InstalmentPlan, plan_id)
    if p is None:
        raise NotFound("plan_not_found", "That instalment plan doesn't exist.")
    return p


def split_evenly(total: Decimal, n: int) -> list[Decimal]:
    """n cent-exact parts that add up to `total` (the remainder goes to the last part)."""
    base = (total / n).quantize(CENT, rounding=ROUND_DOWN)
    parts = [base] * n
    parts[-1] = total - base * (n - 1)
    return parts


def build_schedule(
    principal: Decimal, tenure: int, interest: Decimal, fee: Decimal, first: date
) -> list[tuple[int, date, Decimal, Decimal, Decimal]]:
    ps, is_, fs = split_evenly(principal, tenure), split_evenly(interest, tenure), split_evenly(fee, tenure)
    return [(i + 1, _add_months(first, i, first.day), ps[i], is_[i], fs[i]) for i in range(tenure)]


def create_plan(
    db: Session,
    *,
    kind: str,
    card_id: uuid.UUID,
    label: str,
    principal: Decimal,
    tenure: int,
    conversion_date: date,
    first_billing_date: date,
    interest_total: Decimal = ZERO,
    fee_total: Decimal = ZERO,
    upfront_fee: Decimal = ZERO,
    rate_pct: Decimal | None = None,
    merchant: str | None = None,
    origin_event_id: uuid.UUID | None = None,
    source_account_id: uuid.UUID | None = None,
    record_purchase: dict | None = None,
    already_billed: int = 0,
    source: str = "manual",
    terms_confirmed: bool = True,
) -> InstalmentPlan:
    if kind not in PLAN_KINDS:
        raise Unprocessable("plan_kind_invalid", "Choose EPP, IPP, balance transfer, cash instalment or ABC.")
    card = _card(db, card_id)
    if principal <= ZERO or not (1 <= tenure <= MAX_TENURE):
        raise Unprocessable("plan_invalid", "Enter the amount and the number of months.")
    if min(interest_total, fee_total, upfront_fee) < ZERO:
        raise Unprocessable("amount_invalid", "Interest and fees can't be negative.")
    if not (0 <= already_billed <= tenure):
        raise Unprocessable("plan_invalid", "Already-billed instalments can't be more than the tenure.")
    if first_billing_date < conversion_date:
        raise Unprocessable("plan_dates_invalid", "The first instalment can't be before the conversion.")
    outstanding = -ledger.balance(db, card.ledger_account_id)
    conversion_event_id = None
    if kind in ("epp", "ipp"):
        if record_purchase:  # the purchase is recorded here, once, and the plan only links to it
            if origin_event_id:
                raise Unprocessable("plan_invalid", "Link an existing purchase or record a new one, not both.")
            ev, _ = tx.spend(
                db,
                on=record_purchase.get("date") or conversion_date,
                amount=principal,
                from_account_id=card.id,
                category_code=record_purchase.get("category_code"),
                description=record_purchase.get("description") or label,
                merchant=merchant,
            )
            origin_event_id = ev.id
        elif origin_event_id:
            ev = db.get(TransactionEvent, origin_event_id)
            if ev is None or ev.payment_account_id != card.id or ev.gross_amount < principal:
                raise Unprocessable("origin_invalid", "That purchase isn't on this card, or is smaller than the plan.")
            if db.scalar(
                select(InstalmentPlan.id).where(
                    InstalmentPlan.origin_event_id == origin_event_id, InstalmentPlan.status != "cancelled"
                )
            ):
                raise Conflict("origin_already_converted", "That purchase already has an instalment plan.")
    elif kind == "abc":
        profile = db.get(CreditCardProfile, card.id)
        if principal > outstanding:
            raise Unprocessable("abc_exceeds_balance", "The converted amount can't be more than what you owe.")
        if profile and profile.credit_limit and principal > profile.credit_limit:
            raise Unprocessable("abc_exceeds_limit", "The converted amount must stay within the card limit.")
    elif kind == "cash":
        dst = get_account(db, source_account_id) if source_account_id else None
        if dst is None or not dst.is_liquid:
            raise Unprocessable("funding_invalid", "Choose the bank account the cash was paid into.")
        ev, _ = tx.record_event(
            db,
            kind="cash_instalment",
            on=conversion_date,
            description=f"{label} (cash instalment)",
            gross=principal,
            lines=[
                ledger.Line(dst.ledger_account_id, principal, "cash_movement"),
                ledger.Line(card.ledger_account_id, -principal, "cash_movement"),
            ],
            payment_account_id=card.id,
        )
        conversion_event_id = ev.id
    elif kind == "bt":
        src = get_account(db, source_account_id) if source_account_id else None
        if src is None or src.kind not in ("credit_card", "bnpl") or src.id == card.id:
            raise Unprocessable("transfer_source_invalid", "Choose the other card or BNPL balance being moved.")
        if -ledger.balance(db, src.ledger_account_id) < principal:
            raise Unprocessable("transfer_exceeds_balance", "That's more than you owe on the other account.")
        ev, _ = tx.record_event(
            db,
            kind="balance_transfer",
            on=conversion_date,
            description=f"{label} (balance transfer from {src.nickname})",
            gross=principal,
            lines=[
                ledger.Line(src.ledger_account_id, principal, "cash_movement"),
                ledger.Line(card.ledger_account_id, -principal, "cash_movement"),
            ],
            payment_account_id=card.id,
        )
        conversion_event_id = ev.id
    if upfront_fee > ZERO:  # a one-off conversion / transfer fee is a card fee, separate from the principal
        fev, _ = tx.charge(
            db,
            on=conversion_date,
            amount=upfront_fee,
            account_id=card.id,
            account_code="5920",
            description=f"{label}: plan fee",
        )
        conversion_event_id = conversion_event_id or fev.id
    plan = InstalmentPlan(
        kind=kind,
        card_account_id=card.id,
        label=label,
        merchant=merchant,
        origin_event_id=origin_event_id,
        conversion_event_id=conversion_event_id,
        principal=principal,
        tenure=tenure,
        interest_total=interest_total,
        fee_total=fee_total,
        upfront_fee=upfront_fee,
        rate_pct=rate_pct,
        conversion_date=conversion_date,
        first_billing_date=first_billing_date,
        source=source,
        terms_confirmed=terms_confirmed,
    )
    db.add(plan)
    db.flush()
    for no, due, p, i, f in build_schedule(principal, tenure, interest_total, fee_total, first_billing_date):
        db.add(
            InstalmentScheduleRow(
                plan_id=plan.id,
                instalment_no=no,
                due_date=due,
                principal=p,
                interest=i,
                fee=f,
                status="billed" if no <= already_billed else "unbilled",
            )
        )
    db.flush()
    _sync(db, plan, card)
    if already_billed == tenure:
        plan.status = "completed"
        contracts.cancel_commitment(db, "plan", plan.id, "completed")
    return plan


def _rows(db: Session, plan_id: uuid.UUID) -> list[InstalmentScheduleRow]:
    return list(
        db.scalars(
            select(InstalmentScheduleRow)
            .where(InstalmentScheduleRow.plan_id == plan_id)
            .order_by(InstalmentScheduleRow.instalment_no)
        )
    )


def row_total(r: InstalmentScheduleRow) -> Decimal:
    return r.principal + r.interest + r.fee


def _sync(db: Session, plan: InstalmentPlan, card: FinancialAccount) -> None:
    """FR-COM-19: the plan's schedule becomes commitment occurrences (planning only)."""
    rows = [(r.instalment_no, r.due_date, row_total(r)) for r in _rows(db, plan.id)]
    c = contracts.sync_commitment(
        db,
        source_kind="plan",
        source_id=plan.id,
        kind="card_instalment",
        label=f"{plan.label} ({plan.kind.upper()})",
        settlement_path="via_card",
        rows=rows,
        funding_account_id=card.id,
    )
    plan.commitment_id = c.id if c else None
    if c is not None:  # billed instalments are inside the card payable
        billed = {r.due_date for r in _rows(db, plan.id) if r.status == "billed"}
        for o in db.scalars(select(CommitmentOccurrence).where(CommitmentOccurrence.commitment_id == c.id)):
            if o.due_date in billed and o.status == "expected":
                o.status = "matched"
    db.flush()


def cancel_plan(db: Session, plan_id: uuid.UUID) -> InstalmentPlan:
    plan = get_plan(db, plan_id)
    plan.status = "cancelled"
    contracts.cancel_commitment(db, "plan", plan.id, "cancelled")
    db.flush()
    return plan


# ------------------------------------------------------------------ billing (FR-CC-14)
def bill_due(db: Session, card_id: uuid.UUID, cycle: CardCycle, *, post_charges: bool = False) -> list[dict]:
    """Assign each active plan's next unbilled instalment (due on/before the statement date) to this cycle. Idempotent
    and capped at one instalment per plan per cycle: the dedup key is (plan, instalment no., cycle)."""
    out = []
    for plan in db.scalars(
        select(InstalmentPlan).where(InstalmentPlan.card_account_id == card_id, InstalmentPlan.status == "active")
    ):
        rows = _rows(db, plan.id)
        if any(r.billed_cycle_id == cycle.id for r in rows):
            continue
        nxt = next((r for r in rows if r.status == "unbilled"), None)
        if nxt is None or nxt.due_date > cycle.statement_date:
            continue
        nxt.status, nxt.billed_cycle_id = "billed", cycle.id
        if post_charges and nxt.interest + nxt.fee > ZERO:
            nxt.charge_event_id = _post_plan_charges(db, plan, nxt)
        if all(r.status == "billed" for r in rows):
            plan.status = "completed"
            contracts.cancel_commitment(db, "plan", plan.id, "completed")
        occ = db.scalar(
            select(CommitmentOccurrence).where(
                CommitmentOccurrence.commitment_id == plan.commitment_id, CommitmentOccurrence.due_date == nxt.due_date
            )
        )
        if occ is not None:
            occ.card_cycle_id, occ.status = cycle.id, "matched"
        out.append({"plan_id": str(plan.id), "instalment_no": nxt.instalment_no, "amount": row_total(nxt)})
    db.flush()
    return out


def _post_plan_charges(db: Session, plan: InstalmentPlan, r: InstalmentScheduleRow) -> uuid.UUID:
    """Interest/fees of one billed instalment as card finance charges (financing cost, never spending)."""
    ev = None
    if r.interest > ZERO:
        ev, _ = tx.charge(
            db,
            on=r.due_date,
            amount=r.interest,
            account_id=plan.card_account_id,
            account_code="5910",
            description=f"{plan.label} instalment {r.instalment_no}/{plan.tenure}: interest",
        )
    if r.fee > ZERO:
        fe, _ = tx.charge(
            db,
            on=r.due_date,
            amount=r.fee,
            account_id=plan.card_account_id,
            account_code="5920",
            description=f"{plan.label} instalment {r.instalment_no}/{plan.tenure}: fee",
        )
        ev = ev or fe
    return ev.id


def post_charges(db: Session, plan_id: uuid.UUID, instalment_no: int) -> InstalmentScheduleRow:
    """Post a billed instalment's interest/fee once (never twice; skip if the statement import already posted it)."""
    plan = get_plan(db, plan_id)
    r = next((x for x in _rows(db, plan.id) if x.instalment_no == instalment_no), None)
    if r is None or r.status != "billed":
        raise Unprocessable("instalment_not_billed", "Only billed instalments can have their charges posted.")
    if r.charge_event_id:
        raise Conflict("charges_already_posted", "The interest and fees of this instalment are already recorded.")
    if r.interest + r.fee <= ZERO:
        raise Unprocessable("nothing_to_post", "This instalment has no interest or fees.")
    r.charge_event_id = _post_plan_charges(db, plan, r)
    db.flush()
    return r


# ------------------------------------------------------------------ views and card aggregates
def plan_view(db: Session, plan: InstalmentPlan) -> dict:
    card = db.get(FinancialAccount, plan.card_account_id)
    rows = _rows(db, plan.id)
    billed = [r for r in rows if r.status == "billed"]
    unbilled = [r for r in rows if r.status == "unbilled"]
    monthly = row_total(rows[0]) if rows else ZERO
    total_cost = plan.interest_total + plan.fee_total + plan.upfront_fee
    nxt = unbilled[0] if unbilled else None
    return {
        "id": str(plan.id),
        "kind": plan.kind,
        "label": plan.label,
        "status": plan.status,
        "card_id": str(card.id),
        "card": card.nickname,
        "bank_id": str(card.institution_id) if card.institution_id else None,
        "merchant": plan.merchant,
        "principal": plan.principal,
        "conversion_date": plan.conversion_date.isoformat(),
        "tenure": plan.tenure,
        "monthly_instalment": monthly,
        "rate_pct": plan.rate_pct,
        "interest_total": plan.interest_total,
        "fee_total": plan.fee_total + plan.upfront_fee,
        "total_cost": total_cost,
        "total_payable": plan.principal + total_cost,
        "billed_count": len(billed),
        "billed_principal": sum((r.principal for r in billed), ZERO),
        "unbilled_principal": sum((r.principal for r in unbilled), ZERO),
        "remaining_total": sum((row_total(r) for r in unbilled), ZERO),
        "next_due_date": nxt.due_date.isoformat() if nxt else None,
        "completion_date": rows[-1].due_date.isoformat() if rows else None,
        "terms_confirmed": plan.terms_confirmed,
        "source": plan.source,
        "purchase_linked": plan.origin_event_id is not None,
        "treatment": {
            "epp": "Purchase counted once when you bought it. Instalments are not new spending.",
            "ipp": "Purchase counted once when you bought it. Instalments are not new spending.",
            "bt": "A debt moved from another card. Not spending.",
            "cash": "Borrowing, not income. Interest and fees are financing costs.",
            "abc": "Your card balance became a term loan inside the card limit. Not new spending.",
        }[plan.kind],
        "schedule": [
            {
                "no": r.instalment_no,
                "due_date": r.due_date.isoformat(),
                "principal": r.principal,
                "interest": r.interest,
                "fee": r.fee,
                "total": row_total(r),
                "status": r.status,
                "billed_cycle_id": str(r.billed_cycle_id) if r.billed_cycle_id else None,
            }
            for r in rows
        ],
    }


def list_plans(db: Session, card_id: uuid.UUID | None = None, include_done: bool = False) -> list[dict]:
    q = select(InstalmentPlan).order_by(InstalmentPlan.conversion_date.desc(), InstalmentPlan.id)
    if card_id:
        q = q.where(InstalmentPlan.card_account_id == card_id)
    if not include_done:
        q = q.where(InstalmentPlan.status == "active")
    return [plan_view(db, p) for p in db.scalars(q)]


def active_plans(db: Session, card_id: uuid.UUID, kinds: tuple[str, ...] | None = None) -> list[InstalmentPlan]:
    q = select(InstalmentPlan).where(InstalmentPlan.card_account_id == card_id, InstalmentPlan.status == "active")
    if kinds:
        q = q.where(InstalmentPlan.kind.in_(kinds))
    return list(db.scalars(q))


def unbilled_principal(db: Session, card_id: uuid.UUID, kinds: tuple[str, ...] | None = None) -> Decimal:
    total = ZERO
    for p in active_plans(db, card_id, kinds):
        total += sum((r.principal for r in _rows(db, p.id) if r.status == "unbilled"), ZERO)
    return total


def next_instalments(db: Session, card_id: uuid.UUID, by: date, kinds: tuple[str, ...] | None = None) -> list[dict]:
    """The one instalment per plan that the next statement (dated `by`) will bill. Each plan is counted once."""
    out = []
    for p in active_plans(db, card_id, kinds):
        nxt = next((r for r in _rows(db, p.id) if r.status == "unbilled"), None)
        if nxt is not None and nxt.due_date <= by:
            out.append(
                {
                    "plan_id": str(p.id),
                    "label": p.label,
                    "kind": p.kind,
                    "instalment_no": nxt.instalment_no,
                    "amount": row_total(nxt),
                }
            )
    return out


def cycle_instalments(db: Session, cycle: CardCycle) -> list[dict]:
    """Instalments already billed in this statement: they are INSIDE its balance and minimum (never added again)."""
    out = []
    for r in db.scalars(select(InstalmentScheduleRow).where(InstalmentScheduleRow.billed_cycle_id == cycle.id)):
        p = db.get(InstalmentPlan, r.plan_id)
        out.append(
            {
                "plan_id": str(p.id),
                "label": p.label,
                "kind": p.kind,
                "instalment_no": r.instalment_no,
                "of": p.tenure,
                "amount": row_total(r),
                "inside_statement": True,
            }
        )
    return out


# ------------------------------------------------------------------ detection from statements (FR-INST-05)
NO_OF = re.compile(r"(?<!\d)(\d{1,2})\s*/\s*(\d{1,2})(?!\d)")


def detect_from_statement(db: Session, statement_id: uuid.UUID) -> list[dict]:
    """Instalment rows such as 'EPP 03/12 ...' on an imported card statement. Terms other than the monthly amount and
    the n/N counter are NOT known, so every candidate needs the owner's confirmation (principal is an estimate)."""
    from finsight.imports.models import Statement, StatementLine

    st = db.get(Statement, statement_id)
    if st is None or st.financial_account_id is None:
        raise NotFound("statement_not_found", "That statement doesn't exist or has no card.")
    out = []
    for ln in db.scalars(
        select(StatementLine)
        .where(
            StatementLine.statement_id == statement_id,
            StatementLine.line_type == "instalment",
            StatementLine.state != "removed",
        )
        .order_by(StatementLine.line_no)
    ):
        m = NO_OF.search(ln.description)
        if not m:
            continue
        no, tenure = int(m.group(1)), int(m.group(2))
        if not (1 <= no <= tenure <= MAX_TENURE):
            continue
        label = re.sub(r"\s+", " ", NO_OF.sub("", ln.description)).strip(" -*")
        tracked = any(
            p.tenure == tenure and abs(row_total(_rows(db, p.id)[0]) - ln.amount) <= Decimal("0.05")
            for p in active_plans(db, st.financial_account_id)
        )
        out.append(
            {
                "statement_line_id": str(ln.id),
                "card_id": str(st.financial_account_id),
                "description": ln.description,
                "label": label or "Instalment plan",
                "instalment_no": no,
                "tenure": tenure,
                "monthly_amount": ln.amount,
                "billing_date": (ln.posting_date or ln.txn_date).isoformat(),
                "estimated_principal": (ln.amount * tenure).quantize(CENT),
                "principal_is_estimate": True,
                "already_tracked": tracked,
                "needs_confirmation": True,
            }
        )
    return out


def confirm_detected(
    db: Session,
    *,
    card_id: uuid.UUID,
    kind: str,
    label: str,
    instalment_no: int,
    tenure: int,
    billing_date: date,
    principal: Decimal,
    interest_total: Decimal = ZERO,
    fee_total: Decimal = ZERO,
    rate_pct: Decimal | None = None,
) -> InstalmentPlan:
    """The owner confirmed the terms of a detected plan. Instalments up to the printed number are marked billed."""
    first = _add_months(billing_date, -(instalment_no - 1), billing_date.day)
    return create_plan(
        db,
        kind=kind,
        card_id=card_id,
        label=label,
        principal=principal,
        tenure=tenure,
        conversion_date=first,
        first_billing_date=first,
        interest_total=interest_total,
        fee_total=fee_total,
        rate_pct=rate_pct,
        already_billed=instalment_no,
        source="detected",
        terms_confirmed=True,
    )
