"""Card minimum repayment, payable fields and BNM card rules (FR-CC-10/11/13/14, BR-CC-05/08/09).

- The verified issuer statement figure is authoritative. An *estimate* (only for a statement that has not arrived)
  = ceil(5% x outstanding excluding unbilled plan principal) + contracted monthly EPP/IPP/BTP instalments + ABC
  instalment. The 5% never stands alone and the estimate is always labelled "Estimate" (BR-CC-05).
- Unbilled plan principal is left out of the 5% base because the plan's own instalment term covers it; this is how
  the estimate avoids double counting (BR-CC-09). Issuers differ here (BR-CC-05 'V'), so the components are shown.
- Billed instalments are inside the statement balance and minimum and are only listed as memo (FR-CC-14).
"""

from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.accounts.models import CreditCardProfile, FinancialAccount
from finsight.cards import service as cards
from finsight.cards.models import CardCycle
from finsight.cards.models_p4 import CardMinimumEstimate
from finsight.commitments.service import _add_months
from finsight.core.money import CENT, ZERO
from finsight.instalments import service as plans
from finsight.ledger import service as ledger
from finsight.statutory.models import StatutoryRule
from finsight.statutory.service import RuleNotLoaded, lookup

ESTIMATE_NOTE = (
    "Estimate under BNM's minimum-repayment rule (5% of outstanding plus your EPP/BTP/ABC instalments). "
    "The figure printed on your statement always wins."
)


def card_rule(db: Session, code: str, on: date) -> StatutoryRule | None:
    """FR-CC-11: a card rule from the effective-dated register, or None when it isn't loaded for that date."""
    try:
        return lookup(db, code, on)
    except RuleNotLoaded:
        return None


def next_statement_date(db: Session, card: FinancialAccount, after: date) -> date | None:
    profile = db.get(CreditCardProfile, card.id)
    if not profile or not profile.statement_day:
        return None
    d = _add_months(after, 0, profile.statement_day)
    return d if d > after else _add_months(after, 1, profile.statement_day)


def _issuer_code(db: Session, card: FinancialAccount) -> str | None:
    from finsight.accounts.models import Institution

    inst = db.get(Institution, card.institution_id) if card.institution_id else None
    return inst.code if inst else None


def _arrears(db: Session, card: FinancialAccount, today: date) -> tuple[Decimal, str | None]:
    """Unpaid minimum of the latest statement whose due date has passed — an actual figure, never assumed."""
    latest = db.scalar(
        select(CardCycle).where(CardCycle.card_account_id == card.id).order_by(CardCycle.statement_date.desc()).limit(1)
    )
    if latest is None or latest.due_date >= today:
        return ZERO, None
    remaining = cards.cycle_status(db, latest, today)["remaining_minimum_due"]
    return remaining, latest.statement_date.isoformat() if remaining > ZERO else None


def estimate_minimum(db: Session, card: FinancialAccount, today: date, statement_date: date | None = None) -> dict:
    """Estimate for a statement that hasn't arrived (owner decision C-34-9, 2026-11-04):
    - rule: the card issuer's own effective-dated rule (`card.min_repayment.<ISSUER>`) when loaded; otherwise the
      BNM baseline (PD 19 Dec 2025 para 13.1), said so explicitly — issuers may require more;
    - 5% base = outstanding − unbilled plan principal − the instalments added below (counted once, BR-CC-09);
    - + the instalments the next statement bills (EPP/IPP/BT, ABC);
    - + arrears: the last statement's unpaid minimum once its due date has passed (an actual figure);
    - + over-limit amount and a minimum floor ONLY when the issuer rule says so (never invented);
    - capped at the outstanding balance. The printed statement minimum always replaces it."""
    issuer = _issuer_code(db, card)
    irule = card_rule(db, f"card.min_repayment.{issuer}", today) if issuer else None
    rule = irule or card_rule(db, "card.min_repayment", today)
    if rule is None:
        return {
            "available": False,
            "label": "Estimate",
            "reason": "The minimum-repayment rule isn't loaded for this date, so no estimate is shown.",
        }
    v = rule.value
    pct = Decimal(v["pct_of_outstanding"])
    outstanding = max(ZERO, -ledger.balance(db, card.ledger_account_id, today))
    unbilled = plans.unbilled_principal(db, card.id, plans.STATUTORY_KINDS)
    by = statement_date or _add_months(today, 1, today.day)
    items = plans.next_instalments(db, card.id, by, plans.STATUTORY_KINDS)
    epp_btp = sum((i["amount"] for i in items if i["kind"] in ("epp", "ipp", "bt")), ZERO)
    abc = sum((i["amount"] for i in items if i["kind"] == "abc"), ZERO)
    arrears, arrears_from = _arrears(db, card, today)
    profile = db.get(CreditCardProfile, card.id)
    limit = profile.credit_limit if profile else None
    over_limit = max(ZERO, outstanding - limit) if limit else ZERO
    adds_over_limit = bool(irule and v.get("adds_over_limit"))
    floor = Decimal(v["floor"]) if irule and v.get("floor") is not None else None
    # what is added in full is taken out of the 5% base, so nothing is counted twice
    base = max(ZERO, outstanding - unbilled - arrears - (over_limit if adds_over_limit else ZERO))
    pct_amount = (base * pct / 100).quantize(CENT, rounding=ROUND_CEILING)
    raw = pct_amount + epp_btp + abc + arrears + (over_limit if adds_over_limit else ZERO)
    floored = floor is not None and raw < floor
    amount = ZERO if outstanding == ZERO else min(outstanding, max(raw, floor) if floor is not None else raw)
    issuer_note = (
        f"Your issuer's own rule ({rule.code}) is used."
        if irule
        else "Your card issuer's own minimum-payment terms aren't loaded, so this uses BNM's baseline rule. "
        "Your issuer may require more (for example a minimum floor, or the amount over your limit)."
    )
    return {
        "available": True,
        "label": "Estimate",
        "amount": amount,
        "statement_date": statement_date.isoformat() if statement_date else None,
        "basis": "issuer" if irule else "bnm_baseline",
        "components": {
            "outstanding": outstanding,
            "unbilled_plan_principal_excluded": unbilled,
            "arrears_excluded_from_base": arrears,
            "over_limit_excluded_from_base": over_limit if adds_over_limit else ZERO,
            "base_for_percentage": base,
            "percentage": pct,
            "percentage_amount": pct_amount,
            "epp_btp_instalments": epp_btp,
            "abc_instalment": abc,
            "arrears": arrears,
            "arrears_from_statement": arrears_from,
            "over_limit_amount": over_limit,
            "over_limit_included": adds_over_limit,
            "issuer_floor": floor,
            "floor_applied": floored,
            "capped_at_outstanding": amount == outstanding and outstanding > ZERO,
        },
        "instalments_included": items,
        "rule": {
            "code": rule.code,
            "effective_from": rule.effective_from.isoformat(),
            "source_url": rule.source_url,
            "reviewed_on": rule.reviewed_on.isoformat(),
        },
        "issuer": issuer,
        "issuer_note": issuer_note,
        "note": ESTIMATE_NOTE,
    }


def snapshot_estimate(db: Session, card: FinancialAccount, today: date) -> CardMinimumEstimate | None:
    """Keep the estimate for the next statement so the variance to the actual figure can be shown (FR-CC-13)."""
    sd = next_statement_date(db, card, today)
    est = estimate_minimum(db, card, today, sd)
    if sd is None or not est["available"]:
        return None
    row = db.scalar(
        select(CardMinimumEstimate).where(
            CardMinimumEstimate.card_account_id == card.id, CardMinimumEstimate.statement_date == sd
        )
    )
    comps = {k: str(v) for k, v in est["components"].items() if v is not None and not isinstance(v, bool)}
    comps["basis"], comps["rule_code"] = est["basis"], est["rule"]["code"]  # the source used, kept with it
    if row is None:
        row = CardMinimumEstimate(
            card_account_id=card.id,
            statement_date=sd,
            estimated_minimum=est["amount"],
            components=comps,
            rule_effective_from=date.fromisoformat(est["rule"]["effective_from"]),
        )
        db.add(row)
    elif row.replaced_at is None:  # an estimate that was replaced by an actual is history and stays as it was
        row.estimated_minimum, row.components = est["amount"], comps
    db.flush()
    return row


def on_statement(db: Session, cycle: CardCycle) -> None:
    """A statement arrived: its minimum is the actual. Any kept estimate records the variance; it is never altered."""
    row = db.scalar(
        select(CardMinimumEstimate).where(
            CardMinimumEstimate.card_account_id == cycle.card_account_id,
            CardMinimumEstimate.statement_date == cycle.statement_date,
        )
    )
    if row is not None:
        row.actual_minimum = cycle.minimum_due
        row.variance = cycle.minimum_due - row.estimated_minimum
        row.replaced_at = datetime.now().astimezone()
        db.flush()


def payable_fields(db: Session, card: FinancialAccount, today: date) -> dict:
    """FR-CC-13: actual payable / estimated minimum / planned payment, never merged."""
    cycles = list(
        db.scalars(
            select(CardCycle).where(CardCycle.card_account_id == card.id).order_by(CardCycle.statement_date.desc())
        )
    )
    latest = cycles[0] if cycles else None
    actual = None
    planned_total = ZERO
    if latest:
        st = cards.cycle_status(db, latest, today)
        planned_total = st["planned_total"]
        actual = {
            "label": "Actual (from statement)" if latest.verified else "Actual (entered by you)",
            "statement_date": st["statement_date"],
            "due_date": st["due_date"],
            "statement_balance": st["statement_balance"],
            "minimum_due": st["minimum_due"],
            "remaining_due": st["remaining_due"],
            "remaining_minimum_due": st["remaining_minimum_due"],
            "verified": latest.verified,
            "instalments_inside": plans.cycle_instalments(db, latest),
        }
    # the next statement is the first one dated after the latest statement and not before today
    ref = max(latest.statement_date, today - timedelta(days=1)) if latest else today - timedelta(days=1)
    sd = next_statement_date(db, card, ref)
    est = estimate_minimum(db, card, today, sd)
    snap = db.scalar(
        select(CardMinimumEstimate)
        .where(CardMinimumEstimate.card_account_id == card.id)
        .order_by(CardMinimumEstimate.statement_date.desc())
        .limit(1)
    )
    unbilled_all = plans.unbilled_principal(db, card.id)
    return {
        "card_id": str(card.id),
        "actual_payable": actual,
        "estimated_minimum": est,
        "planned_payment": {"label": "Planned by you", "total": planned_total},
        "last_variance": {
            "statement_date": snap.statement_date.isoformat(),
            "estimated": snap.estimated_minimum,
            "actual": snap.actual_minimum,
            "variance": snap.variance,
        }
        if snap and snap.variance is not None
        else None,
        "unbilled_plan_principal": unbilled_all,
        "memo": "Unbilled instalment principal is shown for information only. It is not added to what is payable.",
    }


def late_charge_check(db: Session, charge: Decimal, outstanding: Decimal, on: date) -> dict:
    """AT-116 / FR-CC-11: validate a printed late-payment charge against BNM para 20.2 (never used to post one)."""
    rule = card_rule(db, "card.late_charge", on)
    if rule is None:
        return {"checked": False, "reason": "The late-charge rule isn't loaded for this date."}
    pct, cap = Decimal(rule.value["pct_of_outstanding"]), Decimal(rule.value["cap"])
    floor = Decimal(rule.value["issuer_minimum_ceiling"])
    ceiling = min((outstanding * pct / 100).quantize(CENT, rounding=ROUND_CEILING), cap)
    allowed = max(ceiling, floor)  # an issuer may set a minimum charge of up to RM10 (para 20.4)
    ok = charge <= allowed
    return {
        "checked": True,
        "ok": ok,
        "charge": charge,
        "maximum_allowed": allowed,
        "formula": f"lower of {pct}% of outstanding or RM{cap}; an issuer minimum of up to RM{floor} is allowed",
        "warning": None if ok else f"A late charge of RM{charge} is above the RM{allowed} allowed by BNM's card rules.",
    }


def utilisation_overview(db: Session, today: date) -> dict:
    rows, tot_limit, tot_out = [], ZERO, ZERO
    for fa in db.scalars(
        select(FinancialAccount).where(FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False))
    ):
        profile = db.get(CreditCardProfile, fa.id)
        limit = profile.credit_limit if profile else None
        out = max(ZERO, -ledger.balance(db, fa.ledger_account_id, today))
        rows.append(
            {
                "card_id": str(fa.id),
                "nickname": fa.nickname,
                "credit_limit": limit,
                "outstanding": out,
                "available_credit": (limit - out) if limit else None,
                "utilisation_pct": (out / limit * 100).quantize(Decimal("0.1")) if limit else None,
                "unbilled_plan_principal": plans.unbilled_principal(db, fa.id),
            }
        )
        if limit:
            tot_limit += limit
            tot_out += out
    return {
        "cards": rows,
        "total_limit": tot_limit,
        "total_outstanding_with_limit": tot_out,
        "total_utilisation_pct": (tot_out / tot_limit * 100).quantize(Decimal("0.1")) if tot_limit else None,
        "cards_without_limit": sum(1 for r in rows if r["credit_limit"] is None),
    }
