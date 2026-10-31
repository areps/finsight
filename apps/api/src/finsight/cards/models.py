import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

COMPONENTS = (
    "purchases",
    "cash_advances",
    "cash_advance_fees",
    "fees",
    "finance_charges",
    "late_charges",
    "instalments_billed",
    "balance_transfers_in",
    "payments",
    "refunds",
    "reversals",
    "adjustments_debit",
    "adjustments_credit",
    "rebates",
)


class CardCycle(IdMixin, CreatedMixin, Base):
    __tablename__ = "card_cycle"
    card_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    statement_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    previous_balance: Mapped[Decimal | None] = mapped_column(MONEY)
    statement_balance: Mapped[Decimal] = mapped_column(MONEY)
    minimum_due: Mapped[Decimal] = mapped_column(MONEY)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        UniqueConstraint("card_account_id", "statement_date"),
        CheckConstraint("due_date > statement_date", name="ck_cycle_due_after_statement"),
        CheckConstraint("minimum_due >= 0", name="ck_cycle_min_nonneg"),
        CheckConstraint("minimum_due <= statement_balance or statement_balance <= 0", name="ck_cycle_min_le_balance"),
        CheckConstraint("source in ('manual','statement')", name="ck_cycle_source"),
    )


class CardCycleRevision(IdMixin, Base):
    __tablename__ = "card_cycle_revision"
    card_cycle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("card_cycle.id"))
    revised_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    previous: Mapped[dict] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(Text)


class CardCycleComponent(IdMixin, Base):
    __tablename__ = "card_cycle_component"
    card_cycle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("card_cycle.id"), index=True)
    component: Mapped[str] = mapped_column(String(24))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    __table_args__ = (CheckConstraint(f"component in {COMPONENTS}", name="ck_component_kind"),)


class CardPaymentAllocation(IdMixin, CreatedMixin, Base):
    __tablename__ = "card_payment_allocation"
    card_cycle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("card_cycle.id"), index=True)
    posting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("posting.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[str] = mapped_column(String(20), default="auto_oldest_open")
    __table_args__ = (
        UniqueConstraint("card_cycle_id", "posting_id", "method", name="uq_card_alloc_cycle_posting_method"),
        CheckConstraint("amount > 0", name="ck_alloc_positive"),
        CheckConstraint("method in ('auto_oldest_open','user')", name="ck_alloc_method"),
    )


class PlannedPayment(IdMixin, CreatedMixin, Base):
    __tablename__ = "planned_payment"
    card_cycle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("card_cycle.id"), index=True)
    from_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    planned_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="planned")
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_planned_positive"),
        CheckConstraint("status in ('planned','done','cancelled')", name="ck_planned_status"),
    )
