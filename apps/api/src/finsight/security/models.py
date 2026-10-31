from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, LargeBinary, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import Base, IdMixin


class AuthCredential(Base):
    __tablename__ = "auth_credential"
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)
    password_hash: Mapped[str] = mapped_column(Text)
    password_version: Mapped[int] = mapped_column(default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("id = 1", name="ck_auth_single_row"),)


class UserSession(Base):
    __tablename__ = "session"
    id_hash: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    password_version: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    absolute_expiry: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(INET)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Base):
    __tablename__ = "login_attempt"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ip: Mapped[str | None] = mapped_column(INET)
    success: Mapped[bool] = mapped_column(Boolean)


class AuditEvent(IdMixin, Base):
    __tablename__ = "audit_event"
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(48))
    detail: Mapped[dict | None] = mapped_column(JSONB)
