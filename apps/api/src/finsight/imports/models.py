"""Documents, extraction jobs and staged statements (Phase 2 design §8). Nothing here is ledger truth:
statement lines become accounting only through the domain services, after the owner accepts them."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import finsight.accounts.models  # noqa: F401  (FK targets: institution, financial_account)
import finsight.income.models  # noqa: F401  (income_source, income_record)
import finsight.ledger.models  # noqa: F401  (posting)
import finsight.transactions.models  # noqa: F401  (transaction_event)
from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

DOC_KINDS = ("bank_statement", "card_statement", "ewallet_statement", "payslip", "other", "unknown")
DOC_STATUS = (
    "uploaded",
    "extracting",
    "staged",
    "drift",
    "needs_manual",
    "awaiting_ai_consent",
    "posted",
    "rejected",
    "failed",
    "cancelled",
)
TIERS = ("T0", "T1", "T2", "T3", "T4")
JOB_STATES = ("queued", "running", "succeeded", "failed", "cancelled")
READINESS = ("ready", "unanchored", "failed")
RECON_STATUS = ("reconciled", "unanchored_confirmed", "exception_approved", "unresolved")
LINE_STATES = ("staged", "duplicate", "posted", "removed")
LINK_KINDS = ("created", "matched", "duplicate")
LINE_TYPES = (
    "purchase",
    "payment",
    "transfer_in",
    "transfer_out",
    "fee",
    "interest_charge",
    "interest_earned",
    "refund",
    "reversal",
    "instalment",
    "cash_advance",
    "balance_transfer",
    "adjustment",
    "cashback",
    "fx_fee",
    "other",
)


class Document(IdMixin, Base):
    __tablename__ = "document"
    kind: Mapped[str] = mapped_column(String(24), default="unknown")
    original_name: Mapped[str] = mapped_column(Text)
    mime: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    storage_key: Mapped[str] = mapped_column(Text)
    work_key: Mapped[str | None] = mapped_column(Text)
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="uploaded")
    institution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("institution.id"))
    financial_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    parser_id: Mapped[str | None] = mapped_column(String(64))
    parser_version: Mapped[str | None] = mapped_column(String(16))
    tier: Mapped[str | None] = mapped_column(String(2))
    layout_signature: Mapped[str | None] = mapped_column(String(64))
    ai_consent: Mapped[str] = mapped_column(String(16), default="none")
    ai_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_calls: Mapped[int] = mapped_column(Integer, default=0)
    ai_result: Mapped[dict | None] = mapped_column(JSONB)  # NFR-AI-04: validated T3 output, reused, never re-sent
    error_code: Mapped[str | None] = mapped_column(String(48))
    error_detail: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[dict] = mapped_column(JSONB, default=dict)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint(f"kind in {DOC_KINDS}", name="ck_document_kind"),
        CheckConstraint(f"status in {DOC_STATUS}", name="ck_document_status"),
        CheckConstraint(f"tier is null or tier in {TIERS}", name="ck_document_tier"),
        CheckConstraint("ai_consent in ('none','approved','declined')", name="ck_document_ai_consent"),
    )


class ImportJob(IdMixin, CreatedMixin, Base):
    __tablename__ = "import_job"
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(16))  # extract | ai_extract
    state: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    error_code: Mapped[str | None] = mapped_column(String(48))
    error_detail: Mapped[str | None] = mapped_column(Text)
    ai_tokens_in: Mapped[int | None] = mapped_column(Integer)
    ai_tokens_out: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(f"state in {JOB_STATES}", name="ck_job_state"),
        CheckConstraint("stage in ('extract','ai_extract')", name="ck_job_stage"),
        Index("ix_job_claim", "state", "run_after"),
    )


class Statement(IdMixin, CreatedMixin, Base):
    __tablename__ = "statement"
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("document.id"), index=True)
    financial_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"), index=True)
    statement_type: Mapped[str] = mapped_column(String(24))  # bank | card | ewallet
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    issue_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    opening_balance: Mapped[Decimal | None] = mapped_column(MONEY)
    closing_balance: Mapped[Decimal | None] = mapped_column(MONEY)
    account_masked: Mapped[str | None] = mapped_column(String(8))
    printed: Mapped[dict] = mapped_column(JSONB, default=dict)
    profile: Mapped[dict] = mapped_column(JSONB, default=dict)
    validation: Mapped[list] = mapped_column(JSONB, default=list)
    readiness: Mapped[str] = mapped_column(String(16), default="failed")
    reconciliation_status: Mapped[str] = mapped_column(String(24), default="unresolved")
    exception_reason: Mapped[str | None] = mapped_column(Text)
    exception_difference: Mapped[Decimal | None] = mapped_column(MONEY)
    exception_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ledger_check: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="staged")
    tier: Mapped[str] = mapped_column(String(2))
    probable_redownload_of: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("statement.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Owner validation (G2 condition 2): header as extracted, the owner's header check, and when the owner confirmed
    # every row and the header against the source document. Independent evidence for extraction accuracy.
    extracted_header: Mapped[dict | None] = mapped_column(JSONB)
    owner_header_check: Mapped[dict | None] = mapped_column(JSONB)
    owner_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("statement_type in ('bank','card','ewallet')", name="ck_statement_type"),
        CheckConstraint(f"readiness in {READINESS}", name="ck_statement_readiness"),
        CheckConstraint(f"reconciliation_status in {RECON_STATUS}", name="ck_statement_recon"),
        CheckConstraint("status in ('staged','posted','rejected')", name="ck_statement_status"),
        CheckConstraint(
            "reconciliation_status <> 'exception_approved' or (exception_reason is not null and "
            "exception_approved_at is not null)",
            name="ck_statement_exception_has_reason",
        ),
    )


class StatementLine(IdMixin, Base):
    __tablename__ = "statement_line"
    statement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("statement.id", ondelete="CASCADE"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[list | None] = mapped_column(JSONB)
    raw_text: Mapped[str | None] = mapped_column(Text)
    txn_date: Mapped[date] = mapped_column(Date)
    posting_date: Mapped[date | None] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    direction: Mapped[str] = mapped_column(String(6))
    running_balance: Mapped[Decimal | None] = mapped_column(MONEY)
    line_type: Mapped[str] = mapped_column(String(24), default="other")
    original_currency: Mapped[str | None] = mapped_column(String(3))
    original_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    card: Mapped[str | None] = mapped_column(String(40))  # card on a multi-card statement (name + last 4)
    owner_check: Mapped[dict | None] = mapped_column(JSONB)  # {"result": ok|wrong, "fields", "note", "at"}
    extracted: Mapped[dict | None] = mapped_column(JSONB)  # values as extracted, before any edit (FR-IMP-13)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    tier: Mapped[str] = mapped_column(String(2))
    state: Mapped[str] = mapped_column(String(16), default="staged")
    flags: Mapped[list] = mapped_column(JSONB, default=list)
    proposal: Mapped[dict] = mapped_column(JSONB, default=dict)
    decision: Mapped[dict | None] = mapped_column(JSONB)
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    removed_reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_sline_amount_positive"),
        CheckConstraint("direction in ('debit','credit')", name="ck_sline_direction"),
        CheckConstraint(f"state in {LINE_STATES}", name="ck_sline_state"),
        CheckConstraint(f"line_type in {LINE_TYPES}", name="ck_sline_type"),
        CheckConstraint(f"tier in {TIERS}", name="ck_sline_tier"),
        UniqueConstraint("statement_id", "line_no", name="uq_sline_no"),
    )


class StatementLineLink(CreatedMixin, Base):
    """Evidence link: a statement line created a posting, or attaches to one that already exists (C3/C5)."""

    __tablename__ = "statement_line_link"
    statement_line_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("statement_line.id", ondelete="CASCADE"), primary_key=True
    )
    posting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("posting.id"), index=True)
    statement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("statement.id", ondelete="CASCADE"))
    link_kind: Mapped[str] = mapped_column(String(16))
    override_reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint(f"link_kind in {LINK_KINDS}", name="ck_link_kind"),
        UniqueConstraint("statement_id", "posting_id", name="uq_link_one_per_statement"),
        Index("uq_link_one_creator", "posting_id", unique=True, postgresql_where=text("link_kind = 'created'")),
    )


class SavedPdfPassword(Base):
    __tablename__ = "saved_pdf_password"
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institution.id"), primary_key=True)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DescriptionRule(IdMixin, CreatedMixin, Base):
    """The owner's own earlier decision for a description on an account, reused as a proposal only."""

    __tablename__ = "description_rule"
    financial_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"))
    direction: Mapped[str] = mapped_column(String(6))
    normalised_description: Mapped[str] = mapped_column(Text)
    treatment: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (UniqueConstraint("financial_account_id", "direction", "normalised_description"),)


class PayslipImport(IdMixin, CreatedMixin, Base):
    """A payslip read from a document, staged for review (FR-INC-03..10). Posting goes through income.service:
    salary is counted once against any bank deposit (INV-07) and history is never rewritten (INV-08)."""

    __tablename__ = "payslip_import"
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document.id", ondelete="CASCADE"), index=True)
    income_source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("income_source.id"))
    employer: Mapped[str | None] = mapped_column(Text)
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    pay_date: Mapped[date | None] = mapped_column(Date)
    stated_gross: Mapped[Decimal | None] = mapped_column(MONEY)
    stated_total_deductions: Mapped[Decimal | None] = mapped_column(MONEY)
    stated_net: Mapped[Decimal | None] = mapped_column(MONEY)
    ytd: Mapped[dict] = mapped_column(JSONB, default=dict)
    validation: Mapped[list] = mapped_column(JSONB, default=list)
    readiness: Mapped[str] = mapped_column(String(16), default="failed")
    status: Mapped[str] = mapped_column(String(16), default="staged")
    tier: Mapped[str] = mapped_column(String(2))
    income_record_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("income_record.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("readiness in ('ready','failed')", name="ck_payslip_readiness"),
        CheckConstraint("status in ('staged','posted','rejected')", name="ck_payslip_status"),
        CheckConstraint(f"tier in {TIERS}", name="ck_payslip_tier"),
    )


class PayslipImportItem(IdMixin, Base):
    __tablename__ = "payslip_import_item"
    payslip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payslip_import.id", ondelete="CASCADE"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    side: Mapped[str] = mapped_column(String(24))
    label: Mapped[str] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(String(24))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    page: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[list | None] = mapped_column(JSONB)
    raw_text: Mapped[str | None] = mapped_column(Text)
    extracted: Mapped[dict | None] = mapped_column(JSONB)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        CheckConstraint("side in ('earning','employee_deduction','employer_contribution')", name="ck_psi_side"),
        CheckConstraint("amount >= 0", name="ck_psi_amount"),
    )
