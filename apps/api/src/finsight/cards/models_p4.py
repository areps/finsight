"""Phase 4 card tables: minimum-payment estimates (kept apart from actuals) and cash reserved for cards."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin


class CardMinimumEstimate(IdMixin, CreatedMixin, Base):
    """FR-CC-13: an *estimated* statutory minimum for a statement that has not arrived yet. It never overwrites
    the statement's actual figure; when the statement arrives the actual and the variance are recorded here."""

    __tablename__ = "card_minimum_estimate"
    card_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    statement_date: Mapped[date] = mapped_column(Date)
    estimated_minimum: Mapped[Decimal] = mapped_column(MONEY)
    components: Mapped[dict] = mapped_column(JSONB, default=dict)
    rule_effective_from: Mapped[date] = mapped_column(Date)
    actual_minimum: Mapped[Decimal | None] = mapped_column(MONEY)
    variance: Mapped[Decimal | None] = mapped_column(MONEY)
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("card_account_id", "statement_date", name="uq_cme_card_statement"),)


class CardCashReserve(IdMixin, CreatedMixin, Base):
    """FR-CC-07 / FR-SHARE-06: cash the owner has explicitly set aside to repay a card. A planning record, never
    posted. `source='rule'` rows come from the optional reimbursement allocation rule and can be released."""

    __tablename__ = "card_cash_reserve"
    card_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    from_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    reserved_on: Mapped[date] = mapped_column(Date)
    released_on: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(8), default="manual")
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_ccr_positive"),
        CheckConstraint("source in ('manual','rule')", name="ck_ccr_source"),
    )
