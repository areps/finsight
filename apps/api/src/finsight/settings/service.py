import calendar
import re
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from finsight.core.errors import Conflict, Unprocessable
from finsight.settings.models import DEFAULTS, ONBOARDING_STEPS, READING_MODES, AppSetting, OnboardingState


def seed_all(db: Session) -> int:
    from finsight.accounts.service import seed_institutions
    from finsight.ledger.service import seed_chart
    from finsight.statutory.service import seed_rules

    n = seed_chart(db) + seed_institutions(db) + seed_rules(db)
    have = {s for (s,) in db.execute(select(OnboardingState.step))}
    for step in ONBOARDING_STEPS:
        if step not in have:
            db.add(OnboardingState(step=step, status="pending"))
            n += 1
    db.flush()
    return n


def get_setting(db: Session, key: str):
    row = db.get(AppSetting, key)
    return row.value if row else DEFAULTS.get(key)


def all_settings(db: Session) -> dict:
    out = dict(DEFAULTS)
    for row in db.scalars(select(AppSetting)):
        out[row.key] = row.value
    out["ai_available"] = ai_available_on_server()
    out["ai_enabled"] = bool(out["ai_enabled"]) and out["ai_available"]
    return out


def ai_available_on_server() -> bool:
    from finsight.core.config import get_settings

    s = get_settings()
    return bool(s.ai_enabled and s.anthropic_api_key)


def patch_settings(db: Session, changes: dict) -> dict:
    for k, v in changes.items():
        if k not in DEFAULTS:
            raise Unprocessable("setting_unknown", f"Unknown setting {k}.")
        if k == "reporting_period" and v not in ("calendar", "salary_cycle"):
            raise Unprocessable("setting_invalid", "Reporting period is 'calendar' or 'salary_cycle'.")
        if isinstance(DEFAULTS[k], bool) and not isinstance(v, bool):  # "false" must never read as True
            raise Unprocessable("setting_invalid", f"{k} must be true or false.")
        if k == "theme" and v not in ("system", "light", "dark"):
            raise Unprocessable("setting_invalid", "Theme is 'system', 'light' or 'dark'.")
        if k == "ai_monthly_token_cap" and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
            raise Unprocessable("setting_invalid", "Monthly AI token cap is a whole number (0 = no AI calls).")
        if k == "unknown_layout_ai" and v not in ("ask", "auto"):
            raise Unprocessable("setting_invalid", "Unknown layouts: 'ask' or 'auto'.")
        if (
            k in ("ai_chat_model", "ai_document_model")
            and v is not None
            and (not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9._:/@-]{1,100}", v))
        ):
            raise Unprocessable("setting_invalid", "A model name is letters, digits and . _ : / @ - only.")
        if k == "document_reading" and v not in READING_MODES:
            raise Unprocessable("setting_invalid", "Document reading is 'local', 'ai' or 'ai_ocr'.")
        if k == "ai_enabled" and v and not ai_available_on_server():
            raise Unprocessable("ai_unavailable", "AI is turned off on this server (FINSIGHT_AI_ENABLED / API key).")
        if k in ("alert_upcoming_days", "alert_card_due_days") and (
            isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 60
        ):
            raise Unprocessable("setting_invalid", f"{k} is a number of days (0–60).")
        if k == "alert_budget_warn_pct" and (isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 100):
            raise Unprocessable("setting_invalid", "The budget warning is a percentage (1–100).")
        if k == "alerts_disabled":
            from finsight.budgets.alerts import TYPES

            if not isinstance(v, list) or any(x not in TYPES for x in v):
                raise Unprocessable("setting_invalid", f"Alert types are: {', '.join(TYPES)}.")
        if k == "forecast_buffer":
            from decimal import Decimal, InvalidOperation

            try:
                d = Decimal(str(v))
            except InvalidOperation:
                raise Unprocessable("setting_invalid", "The buffer is an amount in RM.") from None
            if d < 0 or d != d.quantize(Decimal("0.01")) or d > Decimal("1000000"):
                raise Unprocessable("setting_invalid", "The buffer is RM0 or more, with at most 2 decimals.")
            v = f"{d:.2f}"
        if k == "locale" and v != "en-MY":
            raise Unprocessable("setting_invalid", "Only en-MY is supported.")
        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=v))
        else:
            row.value = v
    db.flush()
    return all_settings(db)


def onboarding(db: Session) -> list[dict]:
    rows = {r.step: r.status for r in db.scalars(select(OnboardingState))}
    return [{"step": s, "status": rows.get(s, "pending")} for s in ONBOARDING_STEPS]


def set_onboarding(db: Session, step: str, status: str) -> list[dict]:
    if step not in ONBOARDING_STEPS or status not in ("pending", "done", "skipped"):
        raise Unprocessable("onboarding_invalid", "Unknown setup step or status.")
    row = db.get(OnboardingState, step)
    if row is None:
        db.add(OnboardingState(step=step, status=status))
    else:
        row.status = status
    db.flush()
    return onboarding(db)


# ------------------------------------------------------------------ reporting periods (FR-PER)
def _payday_on(year: int, month: int, rule: dict) -> date:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(int(rule.get("day", last)), last))


def resolve_period(db: Session, kind: str, anchor: str) -> tuple[date, date]:
    """anchor = 'YYYY-MM'. Salary cycle runs from payday in that month to the day before next payday."""
    try:
        y, m = (int(x) for x in anchor.split("-"))
        date(y, m, 1)
    except (ValueError, TypeError) as e:
        raise Unprocessable("anchor_invalid", "Use YYYY-MM.") from e
    if kind == "calendar":
        return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    if kind != "salary_cycle":
        raise Unprocessable("period_invalid", "Period is 'calendar' or 'salary_cycle'.")
    from finsight.income.models import IncomeSource

    src = db.scalar(
        select(IncomeSource)
        .where(IncomeSource.kind == "salary", IncomeSource.payday_rule.is_not(None), IncomeSource.archived.is_(False))
        .limit(1)
    )
    if src is None:
        raise Conflict("payday_not_configured", "Set your payday in Settings to use the salary-cycle view.")
    start = _payday_on(y, m, src.payday_rule)
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return start, _payday_on(ny, nm, src.payday_rule) - timedelta(days=1)
