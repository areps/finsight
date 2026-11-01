import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, IdMixin

ACCOUNT_CLASSES = ("asset", "liability", "equity", "income", "expense", "suspense")
LINE_ROLES = ("cash_movement", "fund_movement", "accrual", "reclassification", "opening")
FUND_KINDS = ("owned_earmark", "held_for_others", "unresolved", "reserved")
EVIDENCE = ("unverified_manual", "user_confirmed", "statement_reconciled", "superseded")


class LedgerAccount(IdMixin, Base):
    __tablename__ = "ledger_account"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(Text)
    cls: Mapped[str] = mapped_column("class", String(16))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger_account.id"))
    is_leaf: Mapped[bool] = mapped_column(Boolean)
    is_liquid: Mapped[bool] = mapped_column(Boolean, default=False)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    report_group: Mapped[str | None] = mapped_column(String(32))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (CheckConstraint(f"class in {ACCOUNT_CLASSES}", name="ck_ledger_account_class"),)


class Journal(IdMixin, Base):
    __tablename__ = "journal"
    effective_date: Mapped[date] = mapped_column(Date)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(48))
    memo: Mapped[str | None] = mapped_column(Text)
    reverses_journal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("journal.id"))
    corrects_journal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("journal.id"))
    correction_group_id: Mapped[uuid.UUID | None] = mapped_column()
    source: Mapped[str] = mapped_column(String(16), default="manual")
    __table_args__ = (
        CheckConstraint("source in ('manual','import','system')", name="ck_journal_source"),
        CheckConstraint(
            "not (reverses_journal_id is not null and corrects_journal_id is not null)", name="ck_journal_one_link"
        ),
        Index(
            "uq_journal_reversed_once",
            "reverses_journal_id",
            unique=True,
            postgresql_where=text("reverses_journal_id is not null"),
        ),
    )


class Fund(IdMixin, Base):
    __tablename__ = "fund"
    kind: Mapped[str] = mapped_column(String(24))
    label: Mapped[str] = mapped_column(Text)
    counterparty_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("counterparty.id"))
    offset_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger_account.id"))
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(f"kind in {FUND_KINDS}", name="ck_fund_kind"),
        CheckConstraint("status in ('open','resolved')", name="ck_fund_status"),
    )


class Posting(IdMixin, Base):
    __tablename__ = "posting"
    journal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journal.id"), index=True)
    ledger_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger_account.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="MYR")
    fund_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fund.id"))
    line_role: Mapped[str] = mapped_column(String(24))
    category_tag: Mapped[str | None] = mapped_column(String(64))
    counterparty_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("counterparty.id"))
    ref_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    memo: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint("amount <> 0", name="ck_posting_nonzero"),
        CheckConstraint("currency = 'MYR'", name="ck_posting_myr"),
        CheckConstraint(f"line_role in {LINE_ROLES}", name="ck_posting_role"),
        Index("ix_posting_account", "ledger_account_id", "journal_id"),
        Index("ix_posting_fund", "fund_id", postgresql_where=text("fund_id is not null")),
    )


class PostingEvidence(IdMixin, Base):
    """Append-only evidence trail for cash postings (INV-09b/c)."""

    __tablename__ = "posting_evidence"
    posting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("posting.id"), index=True)
    status: Mapped[str] = mapped_column(String(24))
    statement_line_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("statement_line.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint(f"status in {EVIDENCE}", name="ck_evidence_status"),)
