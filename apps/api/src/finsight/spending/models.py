"""Owner-confirmed merchant → category rules (FR-TXN-04, FR-SPEND-02/05). Metadata only; never touches the ledger."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import Base, IdMixin


class MerchantRule(IdMixin, Base):
    __tablename__ = "merchant_rule"
    merchant_key: Mapped[str] = mapped_column(String(80), unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    category_code: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16), default="user")
    confirmations: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("source in ('user')", name="ck_merchant_rule_source"),)


__all__ = ["MerchantRule", "uuid"]
