"""Card instalment plans: EPP / IPP / balance transfer / cash instalment / ABC (FR-INST, FR-CC-12/14)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import MONEY, Base, CreatedMixin, IdMixin

PLAN_KINDS = ("epp", "ipp", "bt", "cash", "abc")


class InstalmentPlan(IdMixin, CreatedMixin, Base):
    __tablename__ = "instalment_plan"
    kind: Mapped[str] = mapped_column(String(8))
    card_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("financial_account.id"), index=True)
    label: Mapped[str] = mapped_column(Text)
    merchant: Mapped[str | None] = mapped_column(Text)
    origin_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    conversion_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    principal: Mapped[Decimal] = mapped_column(MONEY)
    tenure: Mapped[int] = mapped_column(SmallInteger)
    interest_total: Mapped[Decimal] = mapped_column(MONEY, default=0)
    fee_total: Mapped[Decimal] = mapped_column(MONEY, default=0)
    upfront_fee: Mapped[Decimal] = mapped_column(MONEY, default=0)
    rate_pct: Mapped[Decimal | None] = mapped_column(MONEY)
    conversion_date: Mapped[date] = mapped_column(Date)
    first_billing_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="active")
    terms_confirmed: Mapped[bool] = mapped_column(default=True)
    source: Mapped[str] = mapped_column(String(10), default="manual")
    commitment_id: Mapped[uuid.UUID | None] = mapped_column()
    __table_args__ = (
        CheckConstraint(f"kind in {PLAN_KINDS}", name="ck_plan_kind"),
        CheckConstraint("status in ('active','completed','cancelled')", name="ck_plan_status"),
        CheckConstraint("source in ('manual','detected')", name="ck_plan_source"),
        CheckConstraint("principal > 0 and tenure > 0", name="ck_plan_positive"),
        CheckConstraint("interest_total >= 0 and fee_total >= 0 and upfront_fee >= 0", name="ck_plan_costs"),
    )


class InstalmentScheduleRow(IdMixin, Base):
    """One contractual instalment. (plan, no) is unique, and a plan is billed at most once per cycle
    (BR-CC-09 dedup key: plan + instalment no. + cycle)."""

    __tablename__ = "instalment_schedule"
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("instalment_plan.id"), index=True)
    instalment_no: Mapped[int] = mapped_column(SmallInteger)
    due_date: Mapped[date] = mapped_column(Date)
    principal: Mapped[Decimal] = mapped_column(MONEY)
    interest: Mapped[Decimal] = mapped_column(MONEY, default=0)
    fee: Mapped[Decimal] = mapped_column(MONEY, default=0)
    status: Mapped[str] = mapped_column(String(10), default="unbilled")
    billed_cycle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("card_cycle.id"))
    charge_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("transaction_event.id"))
    __table_args__ = (
        UniqueConstraint("plan_id", "instalment_no", name="uq_sched_plan_no"),
        UniqueConstraint("plan_id", "billed_cycle_id", name="uq_sched_plan_cycle"),
        CheckConstraint("status in ('unbilled','billed')", name="ck_sched_status"),
        CheckConstraint("principal >= 0 and interest >= 0 and fee >= 0", name="ck_sched_nonneg"),
    )
