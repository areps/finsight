"""CR-009 assistant (Phase 4.5): conversations, drafts, immutable confirmation audit; journals may record
source='assistant'. Additive.

Revision ID: 0301
Revises: 0201
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0301"
down_revision = "0201"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_session",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "chat_message",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("chat_session.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role in ('owner','assistant','notice')", name="ck_chat_message_role"),
    )
    op.create_index("ix_chat_message_session_id", "chat_message", ["session_id"])
    op.create_table(
        "chat_proposal",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("chat_session.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.Uuid(), sa.ForeignKey("chat_message.id", ondelete="CASCADE")),
        sa.Column("ref", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("why", sa.Text()),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("error", postgresql.JSONB()),
        sa.Column("created_kind", sa.String(24)),
        sa.Column("created_id", sa.Uuid()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("session_id", "ref", name="uq_chat_proposal_ref"),
        sa.CheckConstraint("status in ('draft','invalid','confirmed','discarded')", name="ck_chat_proposal_status"),
        sa.CheckConstraint("status <> 'confirmed' or created_id is not null", name="ck_chat_proposal_created"),
    )
    op.create_index("ix_chat_proposal_session_id", "chat_proposal", ["session_id"])
    op.create_table(
        "chat_confirmation",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("proposal_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("created_kind", sa.String(24), nullable=False),
        sa.Column("created_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("""
    CREATE OR REPLACE FUNCTION finsight_chat_confirmation_immutable() RETURNS trigger AS $$
    BEGIN
      RAISE EXCEPTION 'chat_confirmation is immutable audit evidence' USING ERRCODE = '42501';
    END $$ LANGUAGE plpgsql;
    CREATE TRIGGER trg_chat_confirmation_immutable BEFORE UPDATE OR DELETE ON chat_confirmation
      FOR EACH ROW EXECUTE FUNCTION finsight_chat_confirmation_immutable();
    """)
    op.drop_constraint("ck_journal_source", "journal", type_="check")
    op.create_check_constraint("ck_journal_source", "journal", "source in ('manual','import','system','assistant')")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON chat_session, chat_message, chat_proposal TO finsight_app")
    op.execute("GRANT SELECT, INSERT ON chat_confirmation TO finsight_app")


def downgrade() -> None:
    # journals are immutable: refuse rather than rewrite history if assistant-entered journals exist
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM journal WHERE source = 'assistant') THEN
        RAISE EXCEPTION 'cannot downgrade 0301: journals entered via the assistant exist';
      END IF; END $$""")
    op.drop_constraint("ck_journal_source", "journal", type_="check")
    op.create_check_constraint("ck_journal_source", "journal", "source in ('manual','import','system')")
    op.execute("DROP TRIGGER IF EXISTS trg_chat_confirmation_immutable ON chat_confirmation")
    op.execute("DROP FUNCTION IF EXISTS finsight_chat_confirmation_immutable()")
    op.drop_table("chat_confirmation")
    op.drop_table("chat_proposal")
    op.drop_table("chat_message")
    op.drop_table("chat_session")
