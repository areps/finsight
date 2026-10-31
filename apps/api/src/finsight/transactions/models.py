import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin


class TransactionEvent(IdMixin, CreatedMixin, Base):
    """What happened in the real world, in plain terms (CR-006/007)."""

    __tablename__ = "transaction_event"
    kind: Mapped[str] = mapped_column(String(40))
    effective_date: Mapped[date] = mapped_column(Date, index=True)
    description: Mapped[str] = mapped_column(Text)
    gross_amount: Mapped[Decimal] = mapped_column(MONEY)
    merchant_counterparty_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("counterparty.id"))
    payment_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    __table_args__ = (CheckConstraint("gross_amount > 0", name="ck_event_gross_positive"),)


class EventJournalLink(Base):
    __tablename__ = "event_journal_link"
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transaction_event.id"), primary_key=True)
    journal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journal.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))
    __table_args__ = (
        CheckConstraint(
            "role in ('primary','correction','reversal','classification','allocation',"
            "'settlement','breakdown','reconciliation')",
            name="ck_ejl_role",
        ),
        Index("uq_event_one_primary", "event_id", unique=True, postgresql_where=text("role = 'primary'")),
    )


class EventPortion(IdMixin, Base):
    __tablename__ = "event_portion"
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transaction_event.id"), index=True)
    portion: Mapped[str] = mapped_column(String(16))
    counterparty_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("counterparty.id"))
    category_code: Mapped[str | None] = mapped_column(String(16))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    __table_args__ = (
        CheckConstraint("portion in ('personal','reimbursable','on_behalf','gift_funded')", name="ck_portion_kind"),
        CheckConstraint("amount > 0", name="ck_portion_positive"),
    )


class ReimbursementSettlement(IdMixin, CreatedMixin, Base):
    __tablename__ = "reimbursement_settlement"
    portion_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event_portion.id"), index=True)
    posting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("posting.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    __table_args__ = (
        UniqueConstraint("portion_id", "posting_id"),
        CheckConstraint("amount > 0", name="ck_settlement_positive"),
    )


class IdempotencyRecord(CreatedMixin, Base):
    __tablename__ = "idempotency_record"
    key: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSONB)
    status_code: Mapped[int] = mapped_column()
    note: Mapped[str | None] = mapped_column(Text)
