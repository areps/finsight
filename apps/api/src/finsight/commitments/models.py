"""Commitments are planning records. This module never writes journals or postings (INV-10)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import finsight.cards.models  # noqa: F401  (registers card_cycle for the occurrence foreign key)
from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

KINDS = (
    "subscription",
    "recurring_bill",
    "insurance",
    "bank_financing",
    "non_bank_financing",
    "bnpl_plan",
    "card_instalment",
    "payroll_deduction",
    "other_scheduled",
)
PATHS = ("direct_cash", "via_card", "via_ewallet", "via_bnpl", "payroll_deduction")
CADENCES = ("weekly", "fortnightly", "monthly", "quarterly", "annual")


class Commitment(IdMixin, CreatedMixin, Base):
    __tablename__ = "commitment"
    kind: Mapped[str] = mapped_column(String(24))
    label: Mapped[str] = mapped_column(Text)
    provider_counterparty_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("counterparty.id"))
    status: Mapped[str] = mapped_column(String(16), default="active")
    funding_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    settlement_path: Mapped[str] = mapped_column(String(20))
    financing_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    category_code: Mapped[str | None] = mapped_column(String(16))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    amount_kind: Mapped[str] = mapped_column(String(16), default="fixed")
    original_principal: Mapped[Decimal | None] = mapped_column(MONEY)
    total_payments: Mapped[int | None] = mapped_column()
    source: Mapped[str] = mapped_column(String(16), default="manual")
    origin_candidate_id: Mapped[uuid.UUID | None] = mapped_column()
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(f"kind in {KINDS}", name="ck_commitment_kind"),
        CheckConstraint(f"settlement_path in {PATHS}", name="ck_commitment_path"),
        CheckConstraint("status in ('active','paused','completed','cancelled')", name="ck_commitment_status"),
        CheckConstraint("amount_kind in ('fixed','variable','schedule')", name="ck_commitment_amount_kind"),
        CheckConstraint("source in ('manual','discovered')", name="ck_commitment_source"),
    )


class CommitmentVersion(IdMixin, Base):
    __tablename__ = "commitment_version"
    commitment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commitment.id"), index=True)
    effective_from: Mapped[date] = mapped_column(Date)
    cadence: Mapped[str] = mapped_column(String(16))
    interval_count: Mapped[int] = mapped_column(SmallInteger, default=1)
    due_day: Mapped[int | None] = mapped_column(SmallInteger)
    expected_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    amount_min: Mapped[Decimal | None] = mapped_column(MONEY)
    amount_max: Mapped[Decimal | None] = mapped_column(MONEY)
    reason: Mapped[str] = mapped_column(String(24), default="created")
    __table_args__ = (
        UniqueConstraint("commitment_id", "effective_from"),
        CheckConstraint(f"cadence in {CADENCES}", name="ck_cv_cadence"),
    )


class CommitmentOccurrence(IdMixin, Base):
    __tablename__ = "commitment_occurrence"
    commitment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commitment.id"), index=True)
    due_date: Mapped[date] = mapped_column(Date)
    sequence_no: Mapped[int | None] = mapped_column()
    sequence_total: Mapped[int | None] = mapped_column()
    expected_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    amount_basis: Mapped[str] = mapped_column(String(16), default="fixed")
    status: Mapped[str] = mapped_column(String(16), default="expected")
    card_cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("card_cycle.id"))
    __table_args__ = (
        UniqueConstraint("commitment_id", "due_date"),
        CheckConstraint(
            "status in ('expected','matched','partially_paid','paid','overdue','data_gap',"
            "'skipped','waived','cancelled')",
            name="ck_occ_status",
        ),
        CheckConstraint("amount_basis in ('contract','fixed','estimate')", name="ck_occ_basis"),
    )


class CommitmentPaymentLink(IdMixin, CreatedMixin, Base):
    __tablename__ = "commitment_payment_link"
    occurrence_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commitment_occurrence.id"), index=True)
    posting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("posting.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    link_kind: Mapped[str] = mapped_column(String(20), default="payment")
    linked_by: Mapped[str] = mapped_column(String(16), default="user")
    __table_args__ = (
        UniqueConstraint("occurrence_id", "posting_id"),
        CheckConstraint("amount > 0", name="ck_cpl_positive"),
        CheckConstraint("link_kind in ('charge','payment','fee','refund','early_settlement')", name="ck_cpl_kind"),
    )


class CommitmentNote(IdMixin, CreatedMixin, Base):
    __tablename__ = "commitment_note"
    commitment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commitment.id"))
    note: Mapped[str] = mapped_column(Text)
    data: Mapped[dict | None] = mapped_column(JSONB)
