"""Relationships between transactions (FR-MATCH). A suggestion is metadata until the owner confirms it; confirming
goes through the domain services, never straight to the ledger."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, IdMixin

REL_TYPES = (
    "own_transfer",
    "card_reload",
    "card_repayment",
    "reimbursement",
    "refund",
    "salary_deposit",
    "pass_through",
)


class MatchGroup(IdMixin, Base):
    __tablename__ = "match_group"
    rel_type: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(12), default="suggested")
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    total_out: Mapped[Decimal] = mapped_column(MONEY)
    total_in: Mapped[Decimal] = mapped_column(MONEY)
    difference: Mapped[Decimal] = mapped_column(MONEY)
    reason: Mapped[str] = mapped_column(Text)
    treatment: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSONB, default=list)
    confidence: Mapped[str] = mapped_column(String(8), default="medium")
    confirmable: Mapped[bool] = mapped_column(default=True)
    rule_code: Mapped[str] = mapped_column(String(32))
    rule_version: Mapped[int] = mapped_column(Integer, default=1)
    resolution: Mapped[dict | None] = mapped_column(JSONB)
    first_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status in ('suggested','confirmed','rejected')", name="ck_match_group_status"),
        CheckConstraint(f"rel_type in {REL_TYPES}", name="ck_match_group_type"),
    )


class MatchItem(IdMixin, Base):
    __tablename__ = "match_item"
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("match_group.id", ondelete="CASCADE"), index=True)
    side: Mapped[str] = mapped_column(String(4))
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"), index=True)
    statement_line_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("statement_line.id"))
    fund_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fund.id"))
    portion_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("event_portion.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    label: Mapped[str] = mapped_column(Text)
    item_date: Mapped[date | None] = mapped_column(Date)
    __table_args__ = (CheckConstraint("side in ('out','in')", name="ck_match_item_side"),)
