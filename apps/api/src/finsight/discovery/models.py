"""Commitment discovery records (docs/design/commitments.md §3). Candidates are metadata: they never create
postings (INV-10) and never confirm themselves (FR-COM-08)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, IdMixin

CANDIDATE_STATUS = ("new", "confirmed", "merged", "one_time", "habit", "dismissed", "ignored")
CANDIDATE_TYPES = ("new", "price_change", "completion", "missed_charge")


class CommitmentCandidate(IdMixin, Base):
    __tablename__ = "commitment_candidate"
    fingerprint: Mapped[str] = mapped_column(String(160), unique=True)
    candidate_type: Mapped[str] = mapped_column(String(16), default="new")
    status: Mapped[str] = mapped_column(String(12), default="new")
    merchant_key: Mapped[str] = mapped_column(String(80))
    proposed_kind: Mapped[str] = mapped_column(String(24))
    proposed_label: Mapped[str] = mapped_column(Text)
    provider_name: Mapped[str | None] = mapped_column(Text)
    funding_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    cadence: Mapped[str | None] = mapped_column(String(16))
    amount_profile: Mapped[str | None] = mapped_column(String(10))
    typical_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    amount_min: Mapped[Decimal | None] = mapped_column(MONEY)
    amount_max: Mapped[Decimal | None] = mapped_column(MONEY)
    first_seen: Mapped[date | None] = mapped_column(Date)
    last_seen: Mapped[date | None] = mapped_column(Date)
    occurrences_seen: Mapped[int] = mapped_column(Integer, default=0)
    estimated_next: Mapped[date | None] = mapped_column(Date)
    evidence_quality: Mapped[str] = mapped_column(String(8))
    missing_info: Mapped[list] = mapped_column(JSONB, default=list)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    reason: Mapped[str] = mapped_column(Text)
    matched_commitment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("commitment.id"))
    resolved_commitment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("commitment.id"))
    rule_code: Mapped[str] = mapped_column(String(24))
    rule_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(f"status in {CANDIDATE_STATUS}", name="ck_candidate_status"),
        CheckConstraint(f"candidate_type in {CANDIDATE_TYPES}", name="ck_candidate_type"),
        CheckConstraint("evidence_quality in ('strong','moderate','weak')", name="ck_candidate_quality"),
    )


class CommitmentEvidence(IdMixin, Base):
    __tablename__ = "commitment_evidence"
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("commitment_candidate.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    posting_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("posting.id"))
    statement_line_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("statement_line.id"))
    evidence_kind: Mapped[str] = mapped_column(String(32))
    extracted: Mapped[dict | None] = mapped_column(JSONB)
    description: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    evidence_date: Mapped[date] = mapped_column(Date)
    __table_args__ = (
        CheckConstraint(
            "evidence_kind in ('recurring_match','instalment_reference','provider_token','biller_code',"
            "'known_subscription_merchant','price_change','completion','missed_charge')",
            name="ck_evidence_kind",
        ),
    )


class PatternSuppression(IdMixin, Base):
    __tablename__ = "pattern_suppression"
    merchant_key: Mapped[str] = mapped_column(String(80))
    fingerprint: Mapped[str | None] = mapped_column(String(160))
    action: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("action in ('ignore_merchant','ignore_pattern')", name="ck_suppress_action"),)


class SpendingHabit(IdMixin, Base):
    __tablename__ = "spending_habit"
    merchant_key: Mapped[str] = mapped_column(String(80))
    label: Mapped[str] = mapped_column(Text)
    cadence: Mapped[str | None] = mapped_column(String(16))
    typical_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    origin_candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("commitment_candidate.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
