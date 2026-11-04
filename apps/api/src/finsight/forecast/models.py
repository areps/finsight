"""Monthly health-metric snapshots (FR-HEALTH-02). Figures only; no ledger data."""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import Base


class HealthSnapshot(Base):
    __tablename__ = "health_snapshot"
    month: Mapped[date] = mapped_column(Date, primary_key=True)
    metrics: Mapped[dict] = mapped_column(JSONB)
    data_complete: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
