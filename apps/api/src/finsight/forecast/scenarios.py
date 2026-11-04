"""Phase 5b what-if scenarios (FR-CF-13, FR-CC-09). Simulations only: every scenario is computed in memory from
the forecast engine; nothing is written (no ledger entries, events, commitments, settings or any other record).

Confidence is explicit: the committed view excludes future salary and says so; card minimum-only keeps the debt
that remains at the end of the horizon and discloses that future interest is uncertain."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.core.errors import Unprocessable
from finsight.core.money import CENT, ZERO
from finsight.forecast.service import forecast

KINDS = ("pay_cards_in_full", "pay_minimum_only", "cancel_commitments", "extra_debt_payment", "cut_discretionary")


def _summary(f: dict) -> dict:
    return {
        "committed": {
            "lowest": f["committed"]["lowest"],
            "end": f["committed"]["end"],
            "first_below_buffer": f["committed"]["first_below_buffer"],
            "confidence": "Committed payments only — excludes future salary and estimated spending.",
        },
        "with_estimates": {
            "lowest": f["with_estimates"]["lowest"],
            "end": f["with_estimates"]["end"],
            "first_below_buffer": f["with_estimates"]["first_below_buffer"],
            "confidence": f["with_estimates"]["includes"],
        },
    }


def _card_debt_left(db: Session, today: date, f: dict) -> Decimal:
    """Card debt still owed at the horizon end = owed now − card payments in the forecast (no new spending)."""
    from finsight.accounts.models import FinancialAccount
    from finsight.ledger import service as ledger

    owed = sum(
        (
            max(ZERO, -ledger.balance(db, a.ledger_account_id, today))
            for a in db.scalars(
                select(FinancialAccount).where(
                    FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False)
                )
            )
        ),
        ZERO,
    )
    paid = sum((-x["amount"] for x in f["flows"] if x["group"] == "card"), ZERO)
    return max(ZERO, owed - paid)


def _discretionary_monthly(db: Session, today: date) -> Decimal | None:
    import statistics

    from sqlalchemy import func

    from finsight.budgets.service import _complete_months, personal_spending
    from finsight.ledger.models import Journal
    from finsight.spending.service import nature_of

    first = db.scalar(select(func.min(Journal.effective_date)))
    months = _complete_months(today)
    if first is None or first > months[0][0]:
        return None
    vals = []
    for s, e in months:
        ps = personal_spending(db, s, e)
        vals.append(sum((v["total"] - v["committed"] for c, v in ps.items() if nature_of(c) == "discretionary"), ZERO))
    return Decimal(statistics.median(vals)).quantize(CENT)


def run(db: Session, today: date, kind: str, params: dict | None = None) -> dict:
    params = params or {}
    if kind not in KINDS:
        raise Unprocessable("scenario_invalid", "Choose a scenario.")
    base = forecast(db, today)
    notes: list[str] = []
    debt = None
    if kind == "pay_cards_in_full":
        sc = forecast(db, today, card_payments="full")
        notes.append("Paying each card bill in full avoids card interest; cash leaves on each due date.")
    elif kind == "pay_minimum_only":
        sc = forecast(db, today, card_payments="minimum")
        base_full = forecast(db, today, card_payments="full")
        debt = {
            "card_debt_left_at_end": _card_debt_left(db, today, sc),
            "card_debt_left_if_paid_in_full": _card_debt_left(db, today, base_full),
            "interest_note": "Interest on the unpaid balance is NOT included and is uncertain (it depends on your "
            "card's rate and future spending) — see the minimum-only illustration on Cards.",
        }
        notes.append("Paying only the minimum keeps more cash now but leaves debt that keeps attracting interest.")
    elif kind == "cancel_commitments":
        ids = [str(uuid.UUID(str(i))) for i in params.get("commitment_ids") or []]
        if not ids:
            raise Unprocessable("commitments_required", "Choose which commitments to cancel.")
        sc = forecast(db, today, extra={"remove_commitments": ids})
        notes.append("Only simulated — your commitments are unchanged. Cancel with the provider to make it real.")
    elif kind == "extra_debt_payment":
        amount = Decimal(str(params.get("amount") or 0))
        if amount <= ZERO:
            raise Unprocessable("amount_invalid", "Enter the extra amount.")
        on = date.fromisoformat(params["date"]) if params.get("date") else today
        sc = forecast(
            db, today, extra={"cash_flows": [{"date": on, "amount": -amount, "label": "Extra debt payment (what-if)"}]}
        )
        notes.append(f"RM{amount} less cash on {on}, and RM{amount} less debt — interest saved isn't calculated.")
        debt = {"debt_reduced_by": amount}
    else:  # cut_discretionary
        pct = Decimal(str(params.get("pct", 20)))
        if not ZERO <= pct <= 100:
            raise Unprocessable("pct_invalid", "A cut between 0% and 100%.")
        monthly = _discretionary_monthly(db, today) if pct > ZERO else ZERO  # 0% = the baseline, no history needed
        if monthly is None:
            raise Unprocessable("history_insufficient", "Needs 3 complete months of spending to estimate this.")
        kept = (monthly * pct / 100 * 2).quantize(CENT)  # ≈ 60 days
        sc = base
        notes.append(
            f"Cutting discretionary spending by {pct}% (typically RM{monthly}/month) would keep about "
            f"RM{kept} more over 60 days (Estimate). The forecast lines don't include discretionary "
            "spending, so they don't change."
        )
        debt = {"estimated_cash_kept_60_days": kept, "label": "Estimate"}
    return {
        "kind": kind,
        "simulation": True,
        "persisted": False,
        "baseline": _summary(base),
        "scenario": _summary(sc),
        "difference_end_committed": sc["committed"]["end"] - base["committed"]["end"],
        "debt": debt,
        "notes": notes,
        "label": "Simulation — nothing is saved",
    }
