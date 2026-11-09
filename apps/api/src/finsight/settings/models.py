from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import Base

DEFAULTS = {
    "reporting_period": "calendar",
    "locale": "en-MY",
    "card_remaining_due_counts_credits": False,
    "epf_tracking_enabled": False,
    "reimbursement_reserve_for_card": False,  # FR-SHARE-07: off unless the owner opts in
    "theme": "system",
    "ai_enabled": False,  # owner's switch; effective only if the server also allows AI (FINSIGHT_AI_ENABLED + key)
    "unknown_layout_ai": "ask",  # FR-IMP-04g: ask | auto. Drift always asks (FR-IMP-04f).
    "ai_chat_model": None,  # CR-010: owner's model choice (Settings → discover); None = the server default
    "ai_document_model": None,
    "document_reading": "local",  # CR-010 default for statements: local (parser/OCR) | ai | ai_ocr (AI + full OCR)
    "ai_monthly_token_cap": 2000000,  # NFR-AI-03: T3 stops (manual entry) once this month's tokens reach it
    "alert_upcoming_days": 3,  # Phase 5b alerts (FR-ALERT-02): thresholds configurable, types can be turned off
    "alert_card_due_days": 5,
    "alert_budget_warn_pct": 90,
    "alerts_disabled": [],
    "forecast_buffer": "500.00",  # Phase 5a (owner 2026-11-04): cash you want to keep; RM0 allowed if chosen
}

READING_MODES = ("local", "ai", "ai_ocr")
ONBOARDING_STEPS = ("accounts", "cards", "salary", "first_salary", "done")


class AppSetting(Base):
    __tablename__ = "app_setting"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | str | bool | int | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OnboardingState(Base):
    __tablename__ = "onboarding_state"
    step: Mapped[str] = mapped_column(String(24), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    __table_args__ = (CheckConstraint("status in ('pending','done','skipped')", name="ck_onboarding_status"),)
