import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

ACCOUNT_KINDS = ("bank", "cash", "ewallet", "credit_card", "loan", "bnpl", "investment", "property", "other")
LIQUID_KINDS = {"bank", "cash", "ewallet"}
LOAN_TYPES = ("housing", "asbf", "personal", "hire_purchase", "ptptn", "non_bank", "family")


class Institution(IdMixin, Base):
    __tablename__ = "institution"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    is_islamic_capable: Mapped[bool] = mapped_column(Boolean, default=False)


class Counterparty(IdMixin, CreatedMixin, Base):
    __tablename__ = "counterparty"
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        CheckConstraint("kind in ('person','merchant','employer','organisation')", name="ck_counterparty_kind"),
    )


class FinancialAccount(IdMixin, CreatedMixin, Base):
    __tablename__ = "financial_account"
    kind: Mapped[str] = mapped_column(String(16))
    institution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("institution.id"))
    nickname: Mapped[str] = mapped_column(Text)
    masked_number: Mapped[str | None] = mapped_column(String(8))
    ledger_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger_account.id"), unique=True)
    accrued_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger_account.id"), unique=True)
    loan_type: Mapped[str | None] = mapped_column(String(16))
    is_islamic: Mapped[bool] = mapped_column(Boolean, default=False)
    is_liquid: Mapped[bool] = mapped_column(Boolean)
    opened_on: Mapped[date | None] = mapped_column(Date)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        CheckConstraint(f"kind in {ACCOUNT_KINDS}", name="ck_fa_kind"),
        CheckConstraint("masked_number is null or masked_number ~ '^[0-9]{0,4}$'", name="ck_fa_masked_last4"),
        CheckConstraint(f"loan_type is null or loan_type in {LOAN_TYPES}", name="ck_fa_loan_type"),
    )


class CreditCardProfile(Base):
    __tablename__ = "credit_card_profile"
    financial_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), primary_key=True)
    credit_limit: Mapped[Decimal | None] = mapped_column(MONEY)
    statement_day: Mapped[int | None] = mapped_column(SmallInteger)
    due_day: Mapped[int | None] = mapped_column(SmallInteger)
    remaining_due_counts_credits: Mapped[bool | None] = mapped_column(Boolean)
    __table_args__ = (
        CheckConstraint("statement_day between 1 and 31", name="ck_cc_statement_day"),
        CheckConstraint("due_day between 1 and 31", name="ck_cc_due_day"),
    )


class ReportedFigure(IdMixin, CreatedMixin, Base):
    """Figures stated by a bank/lender/EPF — compared with the ledger, never posted (FR-LED-12)."""

    __tablename__ = "reported_figure"
    financial_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_account.id"))
    subject: Mapped[str] = mapped_column(String(16), default="account")  # 'account' | 'epf'
    kind: Mapped[str] = mapped_column(String(32))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    as_of: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("document.id"))  # Phase 2: statement figures
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint(
            "kind in ('current_outstanding'','statement_balance','lender_outstanding','settlement_quote',"
            "'contractual_obligation','unbilled_charges','official_balance')",
            name="ck_rf_kind",
        ),
    )
