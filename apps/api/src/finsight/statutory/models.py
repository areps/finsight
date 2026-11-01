"""Effective-dated statutory rule register (FR-STAT-01). Values are data with source + review date, never code."""

from datetime import date

from sqlalchemy import CheckConstraint, Date, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import Base, IdMixin


class StatutoryRule(IdMixin, Base):
    __tablename__ = "statutory_rule"
    code: Mapped[str] = mapped_column(String(64))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    value: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16))  # loaded | not_loaded (OI-14: unverified rows are not loaded)
    confidence: Mapped[str] = mapped_column(String(1))  # O official · S secondary · P provisional
    source_url: Mapped[str] = mapped_column(Text)
    reviewed_on: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        UniqueConstraint("code", "effective_from", name="uq_rule_code_from"),
        CheckConstraint("status in ('loaded','not_loaded')", name="ck_rule_status"),
        CheckConstraint("confidence in ('O','S','P')", name="ck_rule_confidence"),
        CheckConstraint("status <> 'loaded' or confidence = 'O'", name="ck_rule_loaded_official_only"),
        CheckConstraint("effective_to is null or effective_to >= effective_from", name="ck_rule_period"),
    )
