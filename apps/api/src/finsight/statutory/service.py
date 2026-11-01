"""Effective-dated statutory rules (FR-STAT-01..06) and the warn-only payslip cross-check (FR-INC-11, BR-SOC-03/04).

- Lookup is always by the pay-period/transaction date; no year is hardcoded (FR-STAT-02).
- A missing or NOT LOADED rule raises RuleNotLoaded: callers show "not checked: rule not loaded" and use the
  payslip value (FR-STAT-04). Nothing is estimated from a plain percentage (FR-STAT-03).
- The cross-check never changes a payslip value; it only warns ("check with HR")."""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from finsight.statutory.models import StatutoryRule
from finsight.statutory.seed import REVIEWED, RULES


class RuleNotLoaded(Exception):
    def __init__(self, code: str, on: date, reason: str = "rule not loaded"):
        super().__init__(f"{code} on {on}: {reason}")
        self.code, self.on, self.reason = code, on, reason


def seed_rules(db: Session) -> int:
    """Idempotent: (code, effective_from) is the key; changed source data updates the row."""
    n = 0
    for code, start, end, value, status, conf, src, note in RULES:
        row = db.scalar(select(StatutoryRule).where(StatutoryRule.code == code, StatutoryRule.effective_from == start))
        if row is None:
            db.add(
                StatutoryRule(
                    code=code,
                    effective_from=start,
                    effective_to=end,
                    value=value,
                    status=status,
                    confidence=conf,
                    source_url=src,
                    note=note,
                    reviewed_on=REVIEWED,
                )
            )
            n += 1
        else:
            row.effective_to, row.value, row.status, row.confidence = end, value, status, conf
            row.source_url, row.note, row.reviewed_on = src, note, REVIEWED
    db.flush()
    return n


def lookup(db: Session, code: str, on: date) -> StatutoryRule:
    row = db.scalar(
        select(StatutoryRule)
        .where(
            StatutoryRule.code == code,
            StatutoryRule.effective_from <= on,
            or_(StatutoryRule.effective_to.is_(None), StatutoryRule.effective_to >= on),
        )
        .order_by(StatutoryRule.effective_from.desc())
        .limit(1)
    )
    if row is None:
        raise RuleNotLoaded(code, on, "no rule for this date")
    if row.status != "loaded":
        raise RuleNotLoaded(code, on, row.note or "rule not loaded")
    return row


def register(db: Session) -> list[dict]:
    """FR-STAT-07: every rule set with status, source and review date (loaded and not loaded)."""
    return [
        {
            "code": r.code,
            "effective_from": r.effective_from.isoformat(),
            "effective_to": r.effective_to.isoformat() if r.effective_to else None,
            "status": r.status,
            "confidence": r.confidence,
            "source_url": r.source_url,
            "reviewed_on": r.reviewed_on.isoformat(),
            "note": r.note,
            "value": r.value,
        }
        for r in db.scalars(select(StatutoryRule).order_by(StatutoryRule.code, StatutoryRule.effective_from))
    ]


# ------------------------------------------------------------------ payslip cross-check (warn-only)
@dataclass
class Finding:
    item: str
    status: str  # ok | check_with_hr | not_checked
    detail: str


def skbbk_expected(db: Session, on: date, worker_status: str, participation: str) -> str:
    """→ 'mandatory' | 'voluntary' | 'none' (no SKBBK rule in force on that date) for the pay date (BR-SOC-03)."""
    try:
        rule = lookup(db, "skbbk.participation", on).value
    except RuleNotLoaded:
        return "none"  # no SKBBK in force on this date (or the rule isn't loaded): nothing is expected
    return rule["foreign" if worker_status == "foreign" else "local"]


def cross_check(
    db: Session, *, on: date, wage: Decimal, items: dict[str, Decimal], worker_status: str, participation: str
) -> list[Finding]:
    """Compare payslip statutory lines with LOADED official rows only. `items` = type → amount on the payslip."""
    out: list[Finding] = []
    # SKBBK participation (works without any band table)
    exp = skbbk_expected(db, on, worker_status, participation)
    has_skbbk = items.get("skbbk", Decimal("0")) > 0
    if exp == "mandatory" and not has_skbbk:
        who = "foreign workers" if worker_status == "foreign" else "everyone until 7 Jul 2026"
        out.append(
            Finding(
                "skbbk",
                "check_with_hr",
                f"Lindung 24 Jam is mandatory for {who} on this pay date, but there's no SKBBK line.",
            )
        )
    elif exp == "voluntary" and not has_skbbk:
        out.append(Finding("skbbk", "ok", "Local worker: Lindung 24 Jam is voluntary; no SKBBK line is fine."))
    elif has_skbbk:
        out.append(Finding("skbbk", "ok", "SKBBK deducted as shown on the payslip."))
    # SOCSO / SKBBK amounts: only above the ceiling, where the loaded top band applies
    try:
        top = lookup(db, "socso.act4.top_band", on).value
        if wage > Decimal(top["applies_above"]):
            for key, field in (("socso", "employee_invalidity"), ("skbbk", "employee_skbbk")):
                got = items.get(key)
                if got is None or (key == "skbbk" and not has_skbbk):
                    continue
                want = Decimal(top[field])
                out.append(
                    Finding(
                        key,
                        "ok" if got == want else "check_with_hr",
                        f"Official table (top band): RM{want}; payslip RM{got}.",
                    )
                )
        else:
            out.append(Finding("socso", "not_checked", "Wage is below the ceiling; those band rows aren't loaded."))
    except RuleNotLoaded as e:
        out.append(Finding("socso", "not_checked", f"Not checked: {e.reason}"))
    for item, code in (("eis", "eis.act800.bands"), ("employee_epf", "epf.third_schedule")):
        try:
            lookup(db, code, on)
        except RuleNotLoaded as e:
            out.append(Finding(item, "not_checked", f"Not checked: {e.reason}"))
    return out


def infer_skbbk_participation(db: Session, source_id: uuid.UUID, on: date, has_skbbk: bool) -> str | None:
    """BR-SOC-04: a local worker's payslip WITH an SKBBK line → participation opted_in from that pay period
    (owner can correct). Without a line nothing is inferred (never assume opted_out)."""
    from finsight.income.service import set_status, status_on

    cur = status_on(db, source_id, on)
    worker = cur.worker_status if cur else "unknown"
    if not has_skbbk or worker == "foreign" or skbbk_expected(db, on, worker, "unknown") != "voluntary":
        return None
    if cur and cur.skbbk_participation == "opted_in":
        return None
    set_status(db, source_id, on, worker, "opted_in")
    return "opted_in"
