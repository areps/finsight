"""BNPL purchases and their (possibly non-monthly) schedules (FR-BNPL)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

CADENCES = ("weekly", "fortnightly", "monthly", "irregular")


class BnplPlan(IdMixin, CreatedMixin, Base):
    __tablename__ = "bnpl_plan"
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    provider: Mapped[str] = mapped_column(Text)
    merchant: Mapped[str | None] = mapped_column(Text)
    purchase_date: Mapped[date] = mapped_column(Date)
    purchase_amount: Mapped[Decimal] = mapped_column(MONEY)
    down_payment: Mapped[Decimal] = mapped_column(MONEY, default=0)
    financed_amount: Mapped[Decimal] = mapped_column(MONEY)
    fee_total: Mapped[Decimal] = mapped_column(MONEY, default=0)
    cadence: Mapped[str] = mapped_column(String(12), default="monthly")
    category_code: Mapped[str] = mapped_column(String(16), default="5599")
    status: Mapped[str] = mapped_column(String(10), default="active")
    purchase_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    commitment_id: Mapped[uuid.UUID | None] = mapped_column()
    __table_args__ = (
        CheckConstraint("status in ('active','completed','cancelled')", name="ck_bnpl_status"),
        CheckConstraint(f"cadence in {CADENCES}", name="ck_bnpl_cadence"),
        CheckConstraint("purchase_amount > 0 and financed_amount > 0 and down_payment >= 0", name="ck_bnpl_amounts"),
        CheckConstraint("fee_total >= 0", name="ck_bnpl_fee"),
    )


class BnplInstalment(IdMixin, Base):
    __tablename__ = "bnpl_instalment"
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bnpl_plan.id"), index=True)
    instalment_no: Mapped[int] = mapped_column(SmallInteger)
    due_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    status: Mapped[str] = mapped_column(String(12), default="due")
    paid_on: Mapped[date | None] = mapped_column(Date)
    paid_via: Mapped[str | None] = mapped_column(String(12))
    paid_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    __table_args__ = (
        UniqueConstraint("plan_id", "instalment_no", name="uq_bnpl_inst_no"),
        CheckConstraint("amount > 0", name="ck_bnpl_inst_positive"),
        CheckConstraint("status in ('due','paid','card_settled')", name="ck_bnpl_inst_status"),
    )
