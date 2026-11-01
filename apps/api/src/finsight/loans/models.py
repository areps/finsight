"""Phase 4 loan contract data: terms, disbursements, contractual schedule, Islamic ibra', asset valuations.

Ledger balances stay in `ledger`; these tables hold contract facts and lender-reported memo figures (FR-LOAN-01)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

CONTRACT_TYPES = ("conventional", "bba", "murabahah", "tawarruq", "musharakah_mutanaqisah", "ujrah", "other")
SALE_BASED = ("bba", "murabahah", "tawarruq")


class LoanTerms(Base):
    __tablename__ = "loan_terms"
    financial_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), primary_key=True)
    lender: Mapped[str | None] = mapped_column(Text)
    lender_kind: Mapped[str] = mapped_column(String(8), default="bank")
    contract_type: Mapped[str] = mapped_column(String(24), default="conventional")
    secured_by_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    purchase_price: Mapped[Decimal | None] = mapped_column(MONEY)
    approved_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    original_principal: Mapped[Decimal | None] = mapped_column(MONEY)
    rate_pct: Mapped[Decimal | None] = mapped_column(MONEY)
    rate_basis: Mapped[str] = mapped_column(String(10), default="reducing")
    rate_kind: Mapped[str] = mapped_column(String(10), default="fixed")
    reference_rate: Mapped[str | None] = mapped_column(String(8))
    spread_pct: Mapped[Decimal | None] = mapped_column(MONEY)
    tenure_months: Mapped[int | None] = mapped_column(SmallInteger)
    instalment_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    due_day: Mapped[int | None] = mapped_column(SmallInteger)
    first_due_date: Mapped[date | None] = mapped_column(Date)
    lock_in_until: Mapped[date | None] = mapped_column(Date)
    flexi: Mapped[bool] = mapped_column(Boolean, default=False)
    payroll_deducted: Mapped[bool] = mapped_column(Boolean, default=False)
    units_financed: Mapped[Decimal | None] = mapped_column(MONEY)
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint(f"contract_type in {CONTRACT_TYPES}", name="ck_lt_contract"),
        CheckConstraint("lender_kind in ('bank','non_bank','employer','govt','family')", name="ck_lt_lender_kind"),
        CheckConstraint("rate_basis in ('reducing','flat')", name="ck_lt_rate_basis"),
        CheckConstraint("rate_kind in ('fixed','floating')", name="ck_lt_rate_kind"),
        CheckConstraint("due_day is null or due_day between 1 and 31", name="ck_lt_due_day"),
    )


class LoanDisbursement(IdMixin, CreatedMixin, Base):
    __tablename__ = "loan_disbursement"
    loan_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    disbursed_on: Mapped[date] = mapped_column(Date)
    principal: Mapped[Decimal] = mapped_column(MONEY)
    upfront_fees: Mapped[Decimal] = mapped_column(MONEY, default=0)
    net_proceeds: Mapped[Decimal] = mapped_column(MONEY)
    to_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"))
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transaction_event.id"))
    __table_args__ = (CheckConstraint("principal > 0 and upfront_fees >= 0", name="ck_ld_amounts"),)


class LoanScheduleRow(IdMixin, Base):
    """Contractual instalment. `source` says whether it is the lender's own schedule or computed from stated terms."""

    __tablename__ = "loan_schedule_row"
    loan_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    instalment_no: Mapped[int] = mapped_column(SmallInteger)
    due_date: Mapped[date] = mapped_column(Date)
    principal: Mapped[Decimal] = mapped_column(MONEY)
    interest: Mapped[Decimal] = mapped_column(MONEY, default=0)
    fee: Mapped[Decimal] = mapped_column(MONEY, default=0)
    source: Mapped[str] = mapped_column(String(10), default="computed")
    __table_args__ = (
        UniqueConstraint("loan_account_id", "instalment_no", name="uq_lsr_loan_no"),
        CheckConstraint("source in ('computed','lender','manual')", name="ck_lsr_source"),
        CheckConstraint("principal >= 0 and interest >= 0 and fee >= 0", name="ck_lsr_nonneg"),
    )


class LoanIbra(IdMixin, CreatedMixin, Base):
    """Ibra' (rebate) figures: memo only, never posted (BR-ISL-01 item 4)."""

    __tablename__ = "loan_ibra"
    loan_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    as_of: Mapped[date] = mapped_column(Date)
    __table_args__ = (CheckConstraint("kind in ('monthly','settlement')", name="ck_ibra_kind"),)


class AssetValuation(IdMixin, CreatedMixin, Base):
    """Estimated market value of a linked asset (property, ASB). Always labelled an estimate; never cash."""

    __tablename__ = "asset_valuation"
    financial_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    value: Mapped[Decimal] = mapped_column(MONEY)
    as_of: Mapped[date] = mapped_column(Date)
    basis: Mapped[str] = mapped_column(String(12), default="estimate")
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (CheckConstraint("basis in ('estimate','statement')", name="ck_av_basis"),)


class ContractCommitment(Base):
    """Which commitment carries a contract's schedule (loan, BNPL, instalment plan). Lets the schedule own its
    occurrences (FR-COM-19) without the commitment engine regenerating them."""

    __tablename__ = "contract_commitment"
    commitment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commitment.id"), primary_key=True)
    source_kind: Mapped[str] = mapped_column(String(10))
    source_id: Mapped[uuid.UUID] = mapped_column()
    __table_args__ = (
        UniqueConstraint("source_kind", "source_id", name="uq_cc_source"),
        CheckConstraint("source_kind in ('loan','bnpl','plan')", name="ck_cc_kind"),
    )
