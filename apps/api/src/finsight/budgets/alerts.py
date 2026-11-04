"""Phase 5b alerts (FR-ALERT-01..03): in-app only, computed deterministically from current data.

Meaningful risks only: a projected shortfall below your buffer, budget overspend / near-limit, upcoming
commitments, card payment due dates, and possible missed payments (past due and unpaid).
De-duplication: each condition has a stable *key* and a *fingerprint* of what matters (date, amount, level). The same
unchanged condition is never raised again (a dismissed alert stays dismissed); if it changes it reappears once; when
it no longer holds it is resolved. Plain, neutral wording — no judgement."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.budgets.models import AlertState
from finsight.core.errors import NotFound
from finsight.core.money import ZERO

TYPES = ("shortfall", "budget", "upcoming", "card_due", "missed")


def _settings(db: Session) -> dict:
    from finsight.settings.service import get_setting

    return {
        "upcoming_days": int(get_setting(db, "alert_upcoming_days") or 3),
        "card_due_days": int(get_setting(db, "alert_card_due_days") or 5),
        "budget_warn_pct": int(get_setting(db, "alert_budget_warn_pct") or 90),
        "disabled": set(get_setting(db, "alerts_disabled") or []),
    }


def conditions(db: Session, today: date) -> list[dict]:
    from finsight.accounts.models import FinancialAccount
    from finsight.budgets.service import budgets
    from finsight.cards import service as cards
    from finsight.cards.models import CardCycle
    from finsight.commitments.models import Commitment, CommitmentOccurrence
    from finsight.forecast.service import forecast

    cfg = _settings(db)
    out: list[dict] = []
    f = forecast(db, today)
    low = f["committed"]["first_below_buffer"]
    if low:
        out.append(
            {
                "type": "shortfall",
                "key": "shortfall",
                "severity": "high",
                "fingerprint": f"{low['date']}|{round(float(low['committed']))}",
                "message": f"Your projected balance drops below your RM{f['buffer']} buffer on {low['date']} "
                f"(about RM{low['committed']}), counting only committed payments. A projection.",
                "link": "/forecast",
            }
        )
    for b in budgets(db, today):
        if b.get("unavailable"):
            continue
        level = "over" if b["overspent"] else "near" if b["pct"] >= cfg["budget_warn_pct"] else None
        if level:
            out.append(
                {
                    "type": "budget",
                    "key": f"budget:{b['id']}:{b['period']['start']}",
                    "fingerprint": level,
                    "severity": "medium" if level == "over" else "low",
                    "message": f"{b['category']}: RM{b['spent']} of RM{b['budget']} used ({b['pct']}%)"
                    + (" — over budget." if level == "over" else "."),
                    "link": "/budgets",
                }
            )
    horizon = today + timedelta(days=cfg["upcoming_days"])
    for o, c in db.execute(
        select(CommitmentOccurrence, Commitment)
        .join(Commitment)
        .where(
            Commitment.status == "active",
            Commitment.kind != "card_instalment",
            CommitmentOccurrence.status.in_(("expected", "partially_paid", "overdue")),
            CommitmentOccurrence.due_date <= horizon,
        )
    ):
        overdue = o.due_date < today
        if overdue:
            out.append(
                {
                    "type": "missed",
                    "key": f"missed:occ:{o.id}",
                    "severity": "high",
                    "fingerprint": f"{o.due_date}|{o.expected_amount}",
                    "message": f"{c.label} was due on {o.due_date} and no payment is linked yet — check whether "
                    "it was paid.",
                    "link": "/commitments",
                }
            )
        elif c.settlement_path != "payroll_deduction":
            out.append(
                {
                    "type": "upcoming",
                    "key": f"upcoming:occ:{o.id}",
                    "severity": "low",
                    "fingerprint": f"{o.due_date}|{o.expected_amount}",
                    "message": f"{c.label}: RM{o.expected_amount or '—'} due {o.due_date}"
                    + (" (charged to your card)" if c.settlement_path == "via_card" else "")
                    + ".",
                    "link": "/debt-calendar",
                }
            )
    for card in db.scalars(
        select(FinancialAccount).where(FinancialAccount.kind == "credit_card", FinancialAccount.archived.is_(False))
    ):
        latest = db.scalar(
            select(CardCycle)
            .where(CardCycle.card_account_id == card.id)
            .order_by(CardCycle.statement_date.desc())
            .limit(1)
        )
        if latest is None:
            continue
        st = cards.cycle_status(db, latest, today)
        if latest.due_date < today and st["remaining_minimum_due"] > ZERO:
            out.append(
                {
                    "type": "missed",
                    "key": f"missed:card:{latest.id}",
                    "severity": "high",
                    "fingerprint": str(st["remaining_minimum_due"]),
                    "message": f"{card.nickname}: RM{st['remaining_minimum_due']} of the minimum was due on "
                    f"{latest.due_date} and isn't recorded as paid.",
                    "link": "/cards",
                }
            )
        elif today <= latest.due_date <= today + timedelta(days=cfg["card_due_days"]) and st["remaining_due"] > ZERO:
            out.append(
                {
                    "type": "card_due",
                    "key": f"card_due:{latest.id}",
                    "severity": "medium",
                    "fingerprint": f"{st['remaining_due']}|{st['remaining_minimum_due']}",
                    "message": f"{card.nickname}: RM{st['remaining_due']} due {latest.due_date} "
                    f"(minimum RM{st['remaining_minimum_due']}).",
                    "link": "/cards",
                }
            )
    return [a for a in out if a["type"] not in cfg["disabled"]]


def sync(db: Session, today: date) -> list[dict]:
    now = datetime.now(UTC)
    current = {a["key"]: a for a in conditions(db, today)}
    rows = {r.key: r for r in db.scalars(select(AlertState))}
    for key, a in current.items():
        r = rows.get(key)
        if r is None:
            db.add(
                AlertState(
                    key=key,
                    type=a["type"],
                    fingerprint=a["fingerprint"],
                    severity=a["severity"],
                    message=a["message"],
                    link=a["link"],
                    status="active",
                )
            )
        elif r.fingerprint != a["fingerprint"] or r.status == "resolved":  # changed or back: raise once more
            r.fingerprint, r.message, r.severity, r.link = a["fingerprint"], a["message"], a["severity"], a["link"]
            r.status, r.seen, r.last_changed, r.resolved_at = "active", False, now, None
        else:
            r.message = a["message"]  # same condition: wording refresh only, never re-raised
    for key, r in rows.items():
        if key not in current and r.status != "resolved":
            r.status, r.resolved_at = "resolved", now
    db.flush()
    order = {"high": 0, "medium": 1, "low": 2}
    active = sorted(
        (r for r in db.scalars(select(AlertState).where(AlertState.status == "active"))),
        key=lambda r: (order.get(r.severity, 3), r.key),
    )
    return [
        {
            "id": str(r.id),
            "type": r.type,
            "severity": r.severity,
            "message": r.message,
            "link": r.link,
            "new": not r.seen,
        }
        for r in active
    ]


def dismiss(db: Session, alert_id) -> None:
    r = db.get(AlertState, alert_id)
    if r is None:
        raise NotFound("alert_not_found", "That alert doesn't exist.")
    r.status, r.seen = "dismissed", True
    db.flush()


def mark_seen(db: Session) -> None:
    for r in db.scalars(select(AlertState).where(AlertState.status == "active", AlertState.seen.is_(False))):
        r.seen = True
    db.flush()
