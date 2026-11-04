"""Phase 5a — everyday decisions (docs/design/phase-5/README.md, G1 approved 2026-11-04).

Deterministic only: nothing here calls AI, and nothing here writes to the ledger. Every forward-looking figure
is a *projection*. Basis labels are kept on every line:
- "Confirmed": a contract, statement or commitment figure (the date/amount is known; the balance is still projected);
- "Estimate": an amount the engine estimated (e.g. next card bill, typical essentials);
- "Projected income": future salary — even when derived from verified payslips and deposits, never guaranteed;
- "Candidate": a possible commitment found by discovery — listed, never totalled.

Two lines are always shown:
- **Committed view**: spendable cash − committed outflows only. No income, no estimated spending, ever.
- **With estimates**: + projected salary − typical essentials (both only when there is enough reliable history).

Money rules (no double counting):
- Opening = spendable cash: bank / cash / eWallet minus held-for-others, earmarked and unresolved money.
  Unused credit limits are never cash.
- A card is paid in its bill, not when you buy: card purchases, card-funded subscriptions, BNPL charged to a card and
  billed EPP instalments only appear inside that card's bill. Unbilled plan principal is excluded from a full-bill
  amount; only the instalment that bill contains is added.
- Items deducted from salary are never cash outflows (the net salary is already lower).
- Internal transfers, reloads and repayments are never "spending" in the essentials estimate."""

import calendar
import statistics
import uuid
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finsight.accounts.models import CreditCardProfile, FinancialAccount
from finsight.core.errors import Unprocessable
from finsight.core.money import CENT, ZERO

HORIZON_DAYS = 60
SALARY_MONTHS = 3
ESSENTIAL_MONTHS = 3
PROJECTION_NOTE = "A projection, not a guarantee: real bills, prices and pay can differ."


# ================================================================== settings
def buffer_amount(db: Session) -> Decimal:
    from finsight.settings.service import get_setting

    v = get_setting(db, "forecast_buffer")
    return Decimal(str(v if v is not None else "500.00")).quantize(CENT)


# ================================================================== helpers
def _month_day(y: int, m: int, day: int) -> date:
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def _next_on_day(after: date, day: int) -> date:
    """First date strictly after `after` that falls on `day` of a month (clamped to the month's last day)."""
    d = _month_day(after.year, after.month, day)
    if d <= after:
        y, m = (after.year + 1, 1) if after.month == 12 else (after.year, after.month + 1)
        d = _month_day(y, m, day)
    return d


def _months_back(today: date, n: int) -> list[tuple[date, date]]:
    """The last n COMPLETE calendar months before `today`'s month, oldest first."""
    out = []
    y, m = today.year, today.month
    for _ in range(n):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        out.append((date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])))
    return list(reversed(out))


def _reversed_events(db: Session) -> set:
    from finsight.transactions.models import EventJournalLink

    return {e for (e,) in db.execute(select(EventJournalLink.event_id).where(EventJournalLink.role == "reversal"))}


# ================================================================== expected net cash salary (FR-INC-17, FR-CF-14)
def expected_salary(db: Session, today: date, until: date | None = None) -> dict:
    """Projected income per salary source: the median of the last 3 net amounts that have a matched bank deposit
    (cash actually received), paid on the owner's confirmed payday. Fewer than 3 such months or no payday → not
    projected at all (never invented). Gross is never used."""
    from finsight.income.models import IncomeRecord, IncomeSource

    until = until or today + timedelta(days=HORIZON_DAYS)
    sources = []
    for src in db.scalars(select(IncomeSource).where(IncomeSource.kind == "salary", IncomeSource.archived.is_(False))):
        recs = list(
            db.scalars(
                select(IncomeRecord)
                .where(
                    IncomeRecord.income_source_id == src.id,
                    IncomeRecord.deposit_event_id.is_not(None),
                    IncomeRecord.net_amount > 0,
                )
                .order_by(IncomeRecord.pay_period_end.desc())
                .limit(SALARY_MONTHS)
            )
        )
        day = (src.payday_rule or {}).get("day")
        item = {"source": src.name, "income_source_id": str(src.id), "months_with_deposit": len(recs)}
        if len(recs) < SALARY_MONTHS:
            item |= {
                "available": False,
                "reason": f"Needs {SALARY_MONTHS} months of net pay matched to a bank deposit "
                f"(found {len(recs)}). Salary is left out rather than guessed.",
            }
        elif not day:
            item |= {"available": False, "reason": "Set your payday for this income source to project salary."}
        else:
            amounts = [r.deposit_amount or r.net_amount for r in recs]
            amount = Decimal(statistics.median(amounts)).quantize(CENT)
            paydays, d = [], today - timedelta(days=1)
            while (d := _next_on_day(d, day)) <= until:
                paydays.append(d)
            item |= {
                "available": True,
                "amount": amount,
                "paydays": [p.isoformat() for p in paydays],
                "basis": f"Median net pay received in {', '.join(r.pay_period_end.strftime('%b %Y') for r in recs)}",
                "label": "Projected income",
            }
        sources.append(item)
    usable = [s for s in sources if s["available"]]
    return {
        "available": bool(usable),
        "sources": sources,
        "monthly_total": sum((s["amount"] for s in usable), ZERO) if usable else None,
        "label": "Projected income",
        "note": "Projected from your own net pay history. Not guaranteed — pay can change or arrive late.",
    }


def next_payday(db: Session, today: date) -> date | None:
    days = [
        date.fromisoformat(p) for s in expected_salary(db, today)["sources"] if s["available"] for p in s["paydays"]
    ]
    return min(days) if days else None


# ================================================================== typical essentials (with-estimates view only)
def essentials(db: Session, today: date) -> dict:
    """Median of the last 3 complete calendar months of *your own* essential spending (personal portions in
    essential categories). Excluded: anything linked to a commitment (forecast separately), confirmed own-account
    movements, reversed entries. Transfers, reloads, card repayments and reimbursements are not spending events at
    all. Unavailable unless all 3 months are reliable: Finsight was tracking an account from the month's start and
    the month has recorded spending."""
    from finsight.commitments.models import CommitmentPaymentLink
    from finsight.ledger.models import Posting
    from finsight.relationships.service import excluded_event_ids
    from finsight.spending.service import ESSENTIAL
    from finsight.transactions.models import EventPortion, TransactionEvent

    months = _months_back(today, ESSENTIAL_MONTHS)
    from finsight.ledger.models import Journal

    first = db.scalar(select(func.min(Journal.effective_date)))  # when Finsight started tracking (opening balances)
    skip = excluded_event_ids(db) | _reversed_events(db)
    committed = {
        e
        for (e,) in db.execute(
            select(Posting.event_id).join(CommitmentPaymentLink, CommitmentPaymentLink.posting_id == Posting.id)
        )
        if e is not None
    }
    per_month, by_method, problems = [], {"cash": ZERO, "card": ZERO}, []
    for start, end in months:
        if first is None or first > start:
            problems.append(f"{start.strftime('%b %Y')}: Finsight wasn't tracking your accounts from the start of it")
            continue
        events = [
            ev
            for ev in db.scalars(
                select(TransactionEvent).where(
                    TransactionEvent.kind.in_(("spend", "shared_purchase", "fund_spend")),
                    TransactionEvent.effective_date.between(start, end),
                )
            )
            if ev.id not in skip and ev.id not in committed
        ]
        if not events:
            problems.append(f"{start.strftime('%b %Y')}: no spending recorded")
            continue
        total = ZERO
        for ev in events:
            acct = db.get(FinancialAccount, ev.payment_account_id) if ev.payment_account_id else None
            for p in db.scalars(select(EventPortion).where(EventPortion.event_id == ev.id)):
                if p.portion in ("personal", "gift_funded") and p.category_code in ESSENTIAL:
                    total += p.amount
                    by_method["card" if acct is not None and acct.kind == "credit_card" else "cash"] += p.amount
        per_month.append({"month": start.strftime("%Y-%m"), "essentials": total})
    if problems:
        return {
            "available": False,
            "reason": "Typical essentials need 3 complete, fully tracked months. " + "; ".join(problems) + ".",
            "months": per_month,
            "label": "Estimate",
        }
    median = Decimal(statistics.median([m["essentials"] for m in per_month])).quantize(CENT)
    total = by_method["cash"] + by_method["card"]
    card_share = (by_method["card"] / total) if total else ZERO
    return {
        "available": True,
        "monthly": median,
        "card_share": card_share.quantize(Decimal("0.0001")),
        "months": per_month,
        "label": "Estimate",
        "basis": "Median of your essential spending in "
        + ", ".join(m["month"] for m in per_month)
        + "; excludes commitments (forecast separately), transfers, reimbursements and duplicates.",
    }


# ================================================================== card bills (paid in the bill, never twice)
def _card_cycles(profile: CreditCardProfile, after: date, today: date, until: date) -> list[tuple[date, date]]:
    """(statement_date, due_date) for statements after `after` (the last recorded statement) whose due date falls
    from today to the horizon — including a statement whose date has passed but that isn't imported yet."""
    out, s = [], after
    while True:
        s = _next_on_day(s, profile.statement_day)
        due = _next_on_day(s, profile.due_day)
        if due > until:
            return out
        if due >= today:
            out.append((s, due))


def _card_lines(
    db: Session,
    today: date,
    until: date,
    mode: str,
    card_charges: list[dict],
    essentials_card: dict,
    removed: set | None = None,
):
    """One cash line per card bill. `mode` full = pay the whole bill, minimum = only the minimum."""
    from finsight.cards import service as cards
    from finsight.cards.minimum import estimate_minimum
    from finsight.cards.models import CardCycle
    from finsight.commitments.models import Commitment, CommitmentOccurrence
    from finsight.instalments.models import InstalmentPlan, InstalmentScheduleRow
    from finsight.instalments.service import row_total, unbilled_principal
    from finsight.ledger import service as ledger

    lines, notes = [], []
    for card in db.scalars(
        select(FinancialAccount).where(FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False))
    ):
        outstanding = max(ZERO, -ledger.balance(db, card.ledger_account_id, today))
        latest = db.scalar(
            select(CardCycle)
            .where(CardCycle.card_account_id == card.id)
            .order_by(CardCycle.statement_date.desc())
            .limit(1)
        )
        billed_due = ZERO
        if latest is not None:
            st = cards.cycle_status(db, latest, today)
            billed_due = st["remaining_due"]
            amt = st["remaining_minimum_due"] if mode == "minimum" else st["remaining_due"]
            if amt > ZERO:
                due = max(latest.due_date, today)
                lines.append(
                    {
                        "date": due,
                        "amount": amt,
                        "group": "card",
                        "basis": "Confirmed",
                        "label": f"{card.nickname}: statement {'minimum' if mode == 'minimum' else 'balance'}"
                        + (" (overdue)" if latest.due_date < today else ""),
                        "card_id": str(card.id),
                    }
                )
        profile = db.get(CreditCardProfile, card.id)
        if not profile or not profile.statement_day or not profile.due_day:
            unbilled_now = outstanding - billed_due
            if unbilled_now > ZERO:
                notes.append(
                    f"{card.nickname}: RM{unbilled_now} not yet billed — set the statement and due day to "
                    "place it in the forecast."
                )
            continue
        cycles = _card_cycles(profile, latest.statement_date if latest else today - timedelta(days=31), today, until)
        prev = latest.statement_date if latest and latest.statement_date >= today - timedelta(days=40) else today
        plan_rows = list(
            db.scalars(
                select(InstalmentScheduleRow)
                .join(InstalmentPlan, InstalmentPlan.id == InstalmentScheduleRow.plan_id)
                .where(
                    InstalmentPlan.card_account_id == card.id,
                    InstalmentPlan.status == "active",
                    InstalmentScheduleRow.status == "unbilled",
                )
            )
        )
        via_card = list(
            db.execute(
                select(CommitmentOccurrence, Commitment)
                .join(Commitment)
                .where(
                    Commitment.status == "active",
                    Commitment.settlement_path == "via_card",
                    Commitment.funding_account_id == card.id,
                    Commitment.kind != "card_instalment",
                    CommitmentOccurrence.status.in_(("expected", "partially_paid", "overdue")),
                    CommitmentOccurrence.due_date >= today,
                )
            )
        )
        for k, (stmt, due) in enumerate(cycles):
            window_start = prev if k == 0 else cycles[k - 1][0]
            if mode == "minimum":
                if k == 0:
                    est = estimate_minimum(db, card, today, stmt)
                    if est["available"] and est["amount"] > ZERO:
                        lines.append(
                            {
                                "date": due,
                                "amount": est["amount"],
                                "group": "card",
                                "basis": "Estimate",
                                "label": f"{card.nickname}: minimum (Estimate)",
                                "card_id": str(card.id),
                            }
                        )
                continue
            committed_amt = ZERO
            if k == 0:  # spending already on the card but not yet billed (excluding unbilled plan principal)
                committed_amt += max(ZERO, outstanding - billed_due - unbilled_principal(db, card.id))
            # first future bill also takes anything due/charged up to its statement date (from today on)
            lo = (lambda d, st=stmt: d <= st) if k == 0 else (lambda d, ws=window_start, st=stmt: ws < d <= st)
            committed_amt += sum((row_total(r) for r in plan_rows if lo(r.due_date)), ZERO)
            committed_amt += sum(
                (o.expected_amount or ZERO for o, c in via_card if lo(o.due_date) and str(c.id) not in (removed or ())),
                ZERO,
            )
            committed_amt += sum(
                (
                    c["amount"]
                    for c in card_charges
                    if c["card_id"] == str(card.id) and c["date"] >= today and lo(c["date"])
                ),
                ZERO,
            )
            if committed_amt > ZERO:
                lines.append(
                    {
                        "date": due,
                        "amount": committed_amt,
                        "group": "card",
                        "basis": "Estimate",
                        "label": f"{card.nickname}: bill for statement {stmt.isoformat()} (Estimate)",
                        "card_id": str(card.id),
                    }
                )
            ess = essentials_card.get((str(card.id), stmt))
            if ess:
                lines.append(
                    {
                        "date": due,
                        "amount": ess,
                        "group": "essentials",
                        "basis": "Estimate",
                        "label": f"{card.nickname}: typical essentials on card (Estimate)",
                        "card_id": str(card.id),
                        "estimate_only": True,
                    }
                )
    return lines, notes


# ================================================================== the forecast
def forecast(
    db: Session,
    today: date,
    days: int = HORIZON_DAYS,
    *,
    card_payments: str = "full",
    extra: dict | None = None,
) -> dict:
    """Daily projected balances for `days` days, two views. `extra` adds a hypothetical purchase (affordability)."""
    from finsight.debtcal.service import _occurrence_items
    from finsight.discovery.models import CommitmentCandidate
    from finsight.reports.service import position

    if card_payments not in ("full", "minimum"):
        raise Unprocessable("card_payments_invalid", "Card payments are either 'full' or 'minimum'.")
    if not 1 <= days <= 120:
        raise Unprocessable("horizon_invalid", "The forecast covers 1–120 days.")
    until = today + timedelta(days=days)
    buf = buffer_amount(db)
    opening = position(db, today)["spendable_cash"]
    extra = extra or {}
    sal = expected_salary(db, today, until)
    ess = essentials(db, today)

    flows: list[dict] = []
    removed = set(extra.get("remove_commitments", []))  # what-if: cancelled commitments (in memory only)
    for i in _occurrence_items(db, today, until):
        if i.get("commitment_id") in removed:
            continue
        if not i["cash"]:
            continue  # charged to a card (inside its bill) or deducted from salary: no separate cash outflow
        flows.append(
            {
                "date": max(date.fromisoformat(i["date"]), today),
                "amount": -i["amount"],
                "group": i["group"],
                "label": i["label"] + (" (overdue)" if i["status"] == "overdue" else ""),
                "basis": "Estimate" if i["status"] == "estimated" else "Confirmed",
            }
        )
    # typical essentials split by how you usually pay: cash part daily, card part in the card bills
    ess_card: dict = {}
    est_flows: list[dict] = []
    if ess["available"]:
        cards_ = list(
            db.scalars(
                select(FinancialAccount)
                .join(CreditCardProfile, CreditCardProfile.financial_account_id == FinancialAccount.id)
                .where(
                    FinancialAccount.kind == "credit_card",
                    FinancialAccount.archived.is_(False),
                    CreditCardProfile.statement_day.is_not(None),
                    CreditCardProfile.due_day.is_not(None),
                )
            )
        )
        share = ess["card_share"] if cards_ else ZERO
        d = today + timedelta(days=1)
        main = cards_[0] if cards_ else None
        cycles = _card_cycles(db.get(CreditCardProfile, main.id), today, today, until) if main else []
        while d <= until:
            daily = ess["monthly"] / calendar.monthrange(d.year, d.month)[1]
            cash_part = (daily * (1 - share)).quantize(CENT)
            if cash_part:
                est_flows.append(
                    {
                        "date": d,
                        "amount": -cash_part,
                        "group": "essentials",
                        "basis": "Estimate",
                        "label": "Typical essentials (Estimate)",
                        "daily": True,
                    }
                )
            if share and main:
                stmt = next((s for s, _ in cycles if s >= d), None)
                if stmt is not None:
                    key = (str(main.id), stmt)
                    ess_card[key] = ess_card.get(key, ZERO) + (daily * share).quantize(CENT)
            d += timedelta(days=1)
    card_charges = []
    if extra.get("method") in ("card", "epp"):
        card_charges = extra.get("card_charges", [])
    card_flows, card_notes = _card_lines(db, today, until, card_payments, card_charges, ess_card, removed)
    for c in card_flows:
        (est_flows if c.get("estimate_only") else flows).append({**c, "amount": -c["amount"]})
    for f in extra.get("cash_flows", []):
        flows.append({**f, "basis": "Hypothetical", "group": "what_if"})
    if sal["available"]:
        for s in sal["sources"]:
            if s["available"]:
                for p in s["paydays"]:
                    est_flows.append(
                        {
                            "date": date.fromisoformat(p),
                            "amount": s["amount"],
                            "group": "salary",
                            "basis": "Projected income",
                            "label": f"{s['source']} net pay (Projected)",
                        }
                    )

    series, bal_c, bal_e = [], opening, opening
    by_day_c: dict = {}
    by_day_e: dict = {}
    for f in flows:
        by_day_c[f["date"]] = by_day_c.get(f["date"], ZERO) + f["amount"]
    for f in est_flows:
        by_day_e[f["date"]] = by_day_e.get(f["date"], ZERO) + f["amount"]
    low_c = low_e = None
    for k in range(days + 1):
        d = today + timedelta(days=k)
        bal_c += by_day_c.get(d, ZERO)
        bal_e += by_day_c.get(d, ZERO) + by_day_e.get(d, ZERO)
        series.append({"date": d.isoformat(), "committed": bal_c, "with_estimates": bal_e})
        if low_c is None or bal_c < low_c[1]:
            low_c = (d, bal_c)
        if low_e is None or bal_e < low_e[1]:
            low_e = (d, bal_e)
    below = lambda key: next((p for p in series if p[key] < buf), None)  # noqa: E731
    cand = [
        {"label": c.proposed_label, "typical_amount": c.typical_amount, "cadence": c.cadence, "basis": "Candidate"}
        for c in db.scalars(select(CommitmentCandidate).where(CommitmentCandidate.status == "new"))
    ]
    listed = [f for f in flows + est_flows if not f.get("daily")]
    listed.sort(key=lambda f: (f["date"], f["label"]))
    return {
        "as_of": today.isoformat(),
        "until": until.isoformat(),
        "label": "Projection",
        "note": PROJECTION_NOTE,
        "opening_spendable": opening,
        "opening_note": "Bank, cash and eWallet money that is yours to use: excludes money held for others, set "
        "aside or of unresolved ownership. Unused credit limits are not cash.",
        "buffer": buf,
        "card_payments": card_payments,
        "salary": sal,
        "essentials": ess,
        "committed": {
            "lowest": {"date": low_c[0].isoformat(), "balance": low_c[1]},
            "first_below_buffer": below("committed"),
            "end": series[-1]["committed"],
            "includes": "Spendable cash minus committed payments only — no income and no estimated spending.",
        },
        "with_estimates": {
            "lowest": {"date": low_e[0].isoformat(), "balance": low_e[1]},
            "first_below_buffer": below("with_estimates"),
            "end": series[-1]["with_estimates"],
            "includes": ("+ projected salary" if sal["available"] else "salary not included (not enough history)")
            + (" − typical essentials" if ess["available"] else "; essentials estimate unavailable"),
        },
        "series": series,
        "flows": [{**f, "date": f["date"].isoformat(), "amount": f["amount"]} for f in listed],
        "essentials_daily_total": sum((f["amount"] for f in est_flows if f.get("daily")), ZERO),
        "candidates": cand,
        "candidates_note": "Possible commitments found in your history — listed, not counted, until you confirm them.",
        "notes": card_notes,
    }


# ================================================================== until payday (FR-CF-10)
def until_payday(db: Session, today: date) -> dict:
    f = forecast(db, today)
    pay = next_payday(db, today)
    end = pay or date.fromisoformat(f["until"])
    # committed payments only (no essentials, no income); before payday, or through the horizon if payday unknown
    due = sum(
        (
            -x["amount"]
            for x in f["flows"]
            if x["amount"] < 0
            and x["basis"] in ("Confirmed", "Estimate")
            and x["group"] != "essentials"
            and (date.fromisoformat(x["date"]) < end if pay else True)
        ),
        ZERO,
    )
    available = f["opening_spendable"] - due - f["buffer"]
    days_left = max(1, (end - today).days)
    per_day = (max(ZERO, available) / days_left).quantize(CENT, rounding=ROUND_DOWN)
    shortfall = next(
        (p for p in f["series"] if date.fromisoformat(p["date"]) < end and p["committed"] < f["buffer"]), None
    )
    return {
        "as_of": today.isoformat(),
        "next_payday": pay.isoformat() if pay else None,
        "payday_note": None
        if pay
        else "Payday unknown (not enough salary history or no payday set): figures run to "
        "the end of the forecast instead.",
        "spendable_now": f["opening_spendable"],
        "committed_before_payday": due,
        "buffer": f["buffer"],
        "available_until_payday": available,
        "safe_per_day": per_day,
        "days_left": days_left,
        "shortfall": {"date": shortfall["date"], "projected_balance": shortfall["committed"]} if shortfall else None,
        "label": "Projection",
        "note": "Safe-to-spend = spendable cash − payments due before payday − your buffer, spread over the days left. "
        + PROJECTION_NOTE,
    }


# ================================================================== can I afford this? (FR-CF-12)
def afford(
    db: Session,
    today: date,
    *,
    amount: Decimal,
    method: str,
    account_id: uuid.UUID | None = None,
    instalments: int | None = None,
    first_due: date | None = None,
) -> dict:
    from finsight.ledger import service as ledger

    if amount <= ZERO:
        raise Unprocessable("amount_invalid", "Enter an amount above RM0.")
    if method not in ("cash", "card", "bnpl", "epp"):
        raise Unprocessable("method_invalid", "Pay by cash, card, BNPL or EPP.")
    acct = db.get(FinancialAccount, account_id) if account_id else None
    extra: dict = {"method": method}
    effects: dict = {"liquid_cash_now": ZERO, "liabilities": [], "upcoming_repayments": []}
    if method == "cash":
        extra["cash_flows"] = [{"date": today, "amount": -amount, "label": "This purchase (what-if)"}]
        effects["liquid_cash_now"] = -amount
    elif method in ("card", "epp"):
        if acct is None or acct.kind != "credit_card":
            raise Unprocessable("card_required", "Choose the card.")
        profile = db.get(CreditCardProfile, acct.id)
        n = instalments if method == "epp" else 1
        if method == "epp" and (not n or n < 2):
            raise Unprocessable("instalments_required", "How many monthly instalments?")
        per = (amount / n).quantize(CENT, rounding=ROUND_CEILING) if n > 1 else amount
        charges, d = [], today
        for k in range(n):
            d = (
                today
                if k == 0 and method == "card"
                else _next_on_day(d, profile.statement_day)
                if profile and profile.statement_day
                else today + timedelta(days=30 * (k + 1))
            )
            last = amount - per * (n - 1) if k == n - 1 else per
            charges.append({"card_id": str(acct.id), "date": d, "amount": last})
        extra["card_charges"] = charges
        outstanding = max(ZERO, -ledger.balance(db, acct.ledger_account_id, today))
        limit = profile.credit_limit if profile else None
        effects["available_credit"] = {
            "before": (limit - outstanding) if limit else None,
            "after": (limit - outstanding - amount) if limit else None,
            "over_limit": bool(limit and outstanding + amount > limit),
        }
        effects["liabilities"].append({"account": acct.nickname, "change": amount})
        effects["upcoming_repayments"] = [
            {
                "date": c["date"].isoformat(),
                "amount": c["amount"],
                "note": "billed on this statement date; paid by its due date",
            }
            for c in charges
        ]
        if method == "epp":
            effects["interest_note"] = (
                "No interest or fee assumed — check your EPP terms; a 0% plan is common but not guaranteed."
            )
    else:  # bnpl
        n = instalments or 3
        start = first_due or today + timedelta(days=30)
        per = (amount / n).quantize(CENT, rounding=ROUND_CEILING)
        flows = []
        for k in range(n):
            d = start + timedelta(days=30 * k)
            flows.append(
                {
                    "date": d,
                    "amount": -(amount - per * (n - 1) if k == n - 1 else per),
                    "label": f"BNPL instalment {k + 1}/{n} (what-if)",
                }
            )
        extra["cash_flows"] = [f for f in flows if f["date"] <= today + timedelta(days=HORIZON_DAYS)]
        effects["liabilities"].append({"account": "BNPL provider", "change": amount})
        effects["upcoming_repayments"] = [{"date": f["date"].isoformat(), "amount": -f["amount"]} for f in flows]
        effects["interest_note"] = "No fees assumed — late fees apply if an instalment is missed."
    before = forecast(db, today)
    after = forecast(db, today, extra=extra)
    buf = before["buffer"]
    low = after["committed"]["lowest"]["balance"]
    low_e = after["with_estimates"]["lowest"]["balance"]
    verdict = "fits" if low >= buf and low_e >= buf else "tight" if low >= ZERO and low_e >= ZERO else "does_not_fit"
    return {
        "amount": amount,
        "method": method,
        "effects": effects,
        "forecast_before": {
            "committed_lowest": before["committed"]["lowest"],
            "with_estimates_lowest": before["with_estimates"]["lowest"],
        },
        "forecast_after": {
            "committed_lowest": after["committed"]["lowest"],
            "with_estimates_lowest": after["with_estimates"]["lowest"],
            "first_below_buffer": after["committed"]["first_below_buffer"],
        },
        "verdict": verdict,
        "verdict_text": {
            "fits": f"Fits: your projected balance stays above your RM{buf} buffer.",
            "tight": f"Tight: you'd dip below your RM{buf} buffer but stay above RM0.",
            "does_not_fit": "Doesn't fit: your projected balance would go below RM0.",
        }[verdict],
        "label": "Projection",
        "note": PROJECTION_NOTE + " Card and BNPL purchases are counted as spending once, when you buy; "
        "the cash leaves when the bill or instalment is paid.",
    }


# ================================================================== debt service & minimum-only (FR-CF-11, FR-CC-09)
def debt_service(db: Session, today: date) -> dict:
    f = forecast(db, today, 30)
    groups: dict[str, Decimal] = {}
    for x in f["flows"]:
        if x["amount"] < 0 and x["group"] in ("card", "loan", "bnpl"):
            groups[x["group"]] = groups.get(x["group"], ZERO) - x["amount"]
    total = sum(groups.values(), ZERO)
    sal = f["salary"]["monthly_total"]
    return {
        "next_30_days": groups,
        "total": total,
        "pct_of_projected_net_salary": (total / sal * 100).quantize(Decimal("0.1")) if sal else None,
        "note": "Card bills include their instalments and any BNPL charged to the card — nothing is subtracted twice."
        + ("" if sal else " Salary not projected (not enough history), so no percentage."),
    }


def minimum_only(db: Session, card: FinancialAccount, today: date) -> dict:
    """FR-CC-09 illustration: paying only 5% each month. Uses the BNM tier-III cap unless you've confirmed a lower
    rate; never presented as your actual cost."""
    from finsight.cards.minimum import card_rule
    from finsight.ledger import service as ledger

    bal = max(ZERO, -ledger.balance(db, card.ledger_account_id, today))
    rule = card_rule(db, "card.finance_charge_caps", today)
    if rule is None or bal == ZERO:
        return {"available": False, "reason": "Nothing owed." if bal == ZERO else "Finance-charge rule not loaded."}
    annual = Decimal(rule.value["retail_annual_pct"]["III"])
    monthly, months, interest, b = annual / 1200, 0, ZERO, bal
    while b > ZERO and months < 600:
        charge = (b * monthly).quantize(CENT)
        pay = max((b * Decimal("0.05")).quantize(CENT, rounding=ROUND_CEILING), min(b + charge, Decimal("1.00")))
        b = b + charge - pay
        interest += charge
        months += 1
        if b < Decimal("1.00"):
            interest += ZERO
            b = ZERO
    return {
        "available": True,
        "balance": bal,
        "assumed_annual_rate_pct": annual,
        "rate_basis": "BNM cap for tier III (18% p.a.) — your card's actual rate may be lower; it's an illustration.",
        "months_to_clear": months,
        "total_interest": interest,
        "label": "Illustration",
        "note": "Assumes no new spending and only the 5% minimum each month. Not your guaranteed cost.",
    }


# ================================================================== health metrics (FR-HEALTH-01/02, FR-SAV-03)
def health(db: Session, today: date) -> dict:
    from finsight.cards.credit_float import credit_float
    from finsight.imports.completeness import overview
    from finsight.reports.service import position

    pos = position(db, today)
    buf = buffer_amount(db)
    ess = essentials(db, today)
    ds = debt_service(db, today)
    cf = credit_float(db, today)
    incomplete = [a["nickname"] for a in overview(db, today)["accounts"] if a["level"] != "current"]
    m = {
        "liquid_net_position": pos["cash_and_bank"] - pos["card_outstanding"],
        "spendable_after_buffer": pos["spendable_cash"] - buf,
        "credit_float_coverage_pct": cf.get("pct_backed_by_cash"),
        "unfunded_card_exposure": cf.get("unfunded_exposure"),
        "debt_service_pct_of_salary": ds["pct_of_projected_net_salary"],
        "months_of_essentials_covered": (pos["spendable_cash"] / ess["monthly"]).quantize(Decimal("0.1"))
        if ess["available"] and ess["monthly"] > ZERO
        else None,
    }
    return {
        "as_of": today.isoformat(),
        "metrics": m,
        "data_complete": not incomplete,
        "incomplete_accounts": incomplete,
        "note": "Property and ASB equity are not cash and are never counted as emergency money."
        + ("" if not incomplete else " Some accounts are missing recent statements, so these figures may be off."),
    }


def snapshot_health(db: Session, today: date) -> dict:
    """Keep one snapshot per month (latest value wins within the month) so metrics have a history (FR-HEALTH-02)."""
    from finsight.forecast.models import HealthSnapshot

    h = health(db, today)
    month = today.replace(day=1)
    row = db.get(HealthSnapshot, month)
    payload = {k: (str(v) if v is not None else None) for k, v in h["metrics"].items()}
    if row is None:
        db.add(HealthSnapshot(month=month, metrics=payload, data_complete=h["data_complete"]))
    else:
        row.metrics, row.data_complete = payload, h["data_complete"]
    db.flush()
    hist = [
        {"month": r.month.strftime("%Y-%m"), "metrics": r.metrics, "data_complete": r.data_complete}
        for r in db.scalars(select(HealthSnapshot).order_by(HealthSnapshot.month))
    ]
    return {**h, "history": hist}


# ================================================================== salary dashboard (FR-INC-18)
def salary_dashboard(db: Session) -> list[dict]:
    from finsight.income.models import IncomeLine, IncomeRecord, IncomeSource

    out = []
    for rec, src in db.execute(
        select(IncomeRecord, IncomeSource)
        .join(IncomeSource, IncomeSource.id == IncomeRecord.income_source_id)
        .order_by(IncomeRecord.pay_period_end.desc())
        .limit(24)
    ):
        lines = list(
            db.scalars(
                select(IncomeLine).where(IncomeLine.income_record_id == rec.id, IncomeLine.revision == rec.revision)
            )
        )
        gross = sum((ln.amount for ln in lines if ln.side == "earning"), ZERO)
        ded = sum((ln.amount for ln in lines if ln.side == "employee_deduction"), ZERO)
        emp = sum((ln.amount for ln in lines if ln.side == "employer_contribution"), ZERO)
        out.append(
            {
                "source": src.name,
                "period": rec.pay_period_end.strftime("%Y-%m"),
                "gross": gross if lines else None,
                "employee_deductions": ded if lines else None,
                "net": rec.net_amount,
                "employer_contributions": emp if lines else None,
                "effective_deduction_pct": (ded / gross * 100).quantize(Decimal("0.1")) if lines and gross else None,
                "deposit_received": rec.deposit_event_id is not None,
                "note": None if lines else "Net only — add the payslip to see the breakdown.",
            }
        )
    return out
