"""CR-009 assistant tables. Proposals are drafts with no authority; only a confirmation runs a domain service.
`chat_confirmation` is the immutable audit evidence (no FK to the session, so deleting a conversation keeps it)."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func  # noqa: F401
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finsight.core.db import Base, IdMixin


class ChatSession(IdMixin, Base):
    __tablename__ = "chat_session"
    title: Mapped[str] = mapped_column(Text, default="New conversation")
    mode: Mapped[str] = mapped_column(String(8), default="setup")  # setup (CR-009) | ask (Phase 5c)
    # Phase 5c consent for Finsight figures: {"scopes": [...], "descriptions": bool, "at": iso} — None = nothing shared
    records_consent: Mapped[dict | None] = mapped_column(JSONB)
    pending_scopes: Mapped[list] = mapped_column(JSONB, default=list)  # scopes Claude asked for but you haven't allowed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatMessage(IdMixin, Base):
    __tablename__ = "chat_message"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_session.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(12))  # owner | assistant | notice
    text: Mapped[str] = mapped_column(Text)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    model: Mapped[str | None] = mapped_column(String(64))
    answer: Mapped[dict | None] = mapped_column(JSONB)  # Phase 5c structured answer (facts / estimates / document / AI)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatAttachment(IdMixin, Base):
    """Phase 5c analysis-only attachment: local copy + local extraction. Deleted with its conversation unless the
    owner imports it into Finsight's permanent document records."""

    __tablename__ = "chat_attachment"
    __table_args__ = (UniqueConstraint("session_id", "ref", name="uq_chat_attachment_ref"),)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_session.id", ondelete="CASCADE"), index=True)
    ref: Mapped[str] = mapped_column(String(8))  # short label Claude uses: d1, d2…
    name: Mapped[str] = mapped_column(Text)
    mime: Mapped[str] = mapped_column(String(80))
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str | None] = mapped_column(Text)
    encrypted: Mapped[bool] = mapped_column(default=False)
    analysis: Mapped[dict] = mapped_column(JSONB, default=dict)
    consent_figures: Mapped[bool] = mapped_column(default=False)  # extracted figures/rows may go to Anthropic
    consent_content: Mapped[bool] = mapped_column(default=False)  # page text / images may go to Anthropic
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purpose: Mapped[str] = mapped_column(String(12), default="analysis")  # analysis | imported
    document_id: Mapped[uuid.UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatShareLog(IdMixin, Base):
    """What was sent to Anthropic, per message: which tool results / document parts, under which consent."""

    __tablename__ = "chat_share_log"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_session.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[uuid.UUID | None] = mapped_column()
    kind: Mapped[str] = mapped_column(String(12))  # records | document | refused
    name: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(Text)
    chars: Mapped[int] = mapped_column(Integer, default=0)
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
