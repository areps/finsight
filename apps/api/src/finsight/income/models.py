import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

INCOME_KINDS = ("salary", "bonus", "commission", "freelance", "rental", "dividend", "other")


class IncomeSource(IdMixin, CreatedMixin, Base):
    __tablename__ = "income_source"
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16), default="salary")
    employer_counterparty_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("counterparty.id"))
    deposit_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    pay_frequency: Mapped[str] = mapped_column(String(16), default="monthly")
    payday_rule: Mapped[dict | None] = mapped_column(JSONB)  # None = not configured (FR-PER-02)
    archived: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (CheckConstraint(f"kind in {INCOME_KINDS}", name="ck_income_kind"),)


class IncomeSourceStatus(IdMixin, Base):
    __tablename__ = "income_source_status"
    income_source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("income_source.id"))
    effective_from: Mapped[date] = mapped_column(Date)
    worker_status: Mapped[str] = mapped_column(String(16), default="unknown")
    skbbk_participation: Mapped[str] = mapped_column(String(16), default="unknown")
    __table_args__ = (
        UniqueConstraint("income_source_id", "effective_from"),
        CheckConstraint("worker_status in ('local','foreign','unknown')", name="ck_iss_worker"),
        CheckConstraint("skbbk_participation in ('opted_in','opted_out','unknown','mandatory')", name="ck_iss_skbbk"),
    )


class IncomeRecord(IdMixin, CreatedMixin, Base):
    __tablename__ = "income_record"
    income_source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("income_source.id"))
    pay_period_start: Mapped[date] = mapped_column(Date)
    pay_period_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))
    net_amount: Mapped[Decimal] = mapped_column(MONEY)
    gross_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    deposit_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    deposit_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    current_breakdown_journal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("journal.id"))
    revision: Mapped[int] = mapped_column(default=0)
    __table_args__ = (
        UniqueConstraint("income_source_id", "pay_period_start", "pay_period_end", name="uq_income_period"),
        CheckConstraint("status in ('net_only','breakdown','payslip_verified')", name="ck_income_status"),
        CheckConstraint("pay_period_end >= pay_period_start", name="ck_income_period"),
    )


class IncomeLine(IdMixin, Base):
    __tablename__ = "income_line"
    income_record_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("income_record.id"), index=True)
    revision: Mapped[int] = mapped_column()
    line_type: Mapped[str] = mapped_column(String(32))
    side: Mapped[str] = mapped_column(String(24))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    label: Mapped[str | None] = mapped_column(Text)
    # FR-INC-08: zakat via payroll — tax-rebate eligible? null = not confirmed by the owner (never assumed)
    rebate_eligible: Mapped[bool | None] = mapped_column()
    __table_args__ = (
        CheckConstraint(
            "side in ('earning','employee_deduction','employer_contribution','other')", name="ck_income_line_side"
        ),
        CheckConstraint("amount >= 0", name="ck_income_line_nonneg"),
    )
