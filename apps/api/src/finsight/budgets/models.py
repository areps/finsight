"""Phase 5b planning records: budgets, savings goals and alert state. Planning only — nothing here posts to the
ledger, and earmarking/goal changes never change net worth."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, IdMixin


class Budget(IdMixin, Base):
    __tablename__ = "budget"
    __table_args__ = (UniqueConstraint("category_code", "period_kind", name="uq_budget_category_period"),)
    category_code: Mapped[str] = mapped_column(String(16))  # a category (includes its subcategories) or a leaf
    period_kind: Mapped[str] = mapped_column(String(16))  # calendar | salary_cycle
    amount: Mapped[Decimal] = mapped_column(MONEY)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SavingsGoal(IdMixin, Base):
    __tablename__ = "savings_goal"
    name: Mapped[str] = mapped_column(Text)
    target_amount: Mapped[Decimal] = mapped_column(MONEY)
    target_date: Mapped[date | None] = mapped_column(Date)
    fund_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fund.id"))  # an owned earmark ("set aside")
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))  # a savings account
    allocated_amount: Mapped[Decimal | None] = mapped_column(MONEY)  # this goal's share; None = share what's left
    status: Mapped[str] = mapped_column(String(12), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AlertState(IdMixin, Base):
    """One row per condition key. The same unchanged condition (same fingerprint) is never raised again."""

    __tablename__ = "alert_state"
    key: Mapped[str] = mapped_column(Text, unique=True)
    type: Mapped[str] = mapped_column(String(24))
    fingerprint: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | dismissed | resolved
    severity: Mapped[str] = mapped_column(String(8))
    message: Mapped[str] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_changed: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seen: Mapped[bool] = mapped_column(Boolean, default=False)
