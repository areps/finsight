"""CR-009 assistant tables. Proposals are drafts with no authority; only a confirmation runs a domain service.
`chat_confirmation` is the immutable audit evidence (no FK to the session, so deleting a conversation keeps it)."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import Base, IdMixin


class ChatSession(IdMixin, Base):
    __tablename__ = "chat_session"
    title: Mapped[str] = mapped_column(Text, default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatMessage(IdMixin, Base):
    __tablename__ = "chat_message"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_session.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(12))  # owner | assistant | notice
    text: Mapped[str] = mapped_column(Text)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    model: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatProposal(IdMixin, Base):
    __tablename__ = "chat_proposal"
    __table_args__ = (UniqueConstraint("session_id", "ref", name="uq_chat_proposal_ref"),)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_session.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("chat_message.id", ondelete="CASCADE"))
    ref: Mapped[str] = mapped_column(String(16))  # short id Claude uses to refer to it ("a1")
    kind: Mapped[str] = mapped_column(String(24))
    schema_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSONB)
    why: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | invalid | confirmed | discarded
    error: Mapped[dict | None] = mapped_column(JSONB)
    created_kind: Mapped[str | None] = mapped_column(String(24))
    created_id: Mapped[uuid.UUID | None] = mapped_column()
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatConfirmation(IdMixin, Base):
    """Immutable (DB trigger): which proposal created which object, with the exact payload confirmed."""

    __tablename__ = "chat_confirmation"
    proposal_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    session_id: Mapped[uuid.UUID] = mapped_column()
    kind: Mapped[str] = mapped_column(String(24))
    schema_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSONB)
    payload_sha256: Mapped[str] = mapped_column(String(64))
    created_kind: Mapped[str] = mapped_column(String(24))
    created_id: Mapped[uuid.UUID] = mapped_column()
    event_id: Mapped[uuid.UUID | None] = mapped_column()
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
