"""Phase 5c Ask Your Money: attachments (analysis-only), share log, consent on the conversation, structured answers.
Additive.

Revision ID: 0601
Revises: 0502
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '0601'
down_revision = '0502'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('chat_session', sa.Column('mode', sa.String(8), nullable=False, server_default='setup'))
    op.add_column('chat_session', sa.Column('records_consent', postgresql.JSONB()))
    op.add_column('chat_session', sa.Column('pending_scopes', postgresql.JSONB(), nullable=False, server_default='[]'))
    op.add_column('chat_message', sa.Column('answer', postgresql.JSONB()))
    op.create_table(
        'chat_attachment',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('session_id', sa.Uuid(), sa.ForeignKey('chat_session.id', ondelete='CASCADE'), nullable=False),
        sa.Column('ref', sa.String(8), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('mime', sa.String(80), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('storage_key', sa.Text()),
        sa.Column('encrypted', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('analysis', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.Column('consent_figures', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('consent_content', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('consent_at', sa.DateTime(timezone=True)),
        sa.Column('purpose', sa.String(12), nullable=False, server_default='analysis'),
        sa.Column('document_id', sa.Uuid()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('session_id', 'ref', name='uq_chat_attachment_ref'),
        sa.CheckConstraint("purpose in ('analysis','imported')", name='ck_chat_attachment_purpose'),
    )
    op.create_index('ix_chat_attachment_session_id', 'chat_attachment', ['session_id'])
    op.create_table(
        'chat_share_log',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('session_id', sa.Uuid(), sa.ForeignKey('chat_session.id', ondelete='CASCADE'), nullable=False),
        sa.Column('message_id', sa.Uuid()),
        sa.Column('kind', sa.String(12), nullable=False),
        sa.Column('name', sa.String(40), nullable=False),
        sa.Column('detail', sa.Text()),
        sa.Column('chars', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_chat_share_log_session_id', 'chat_share_log', ['session_id'])
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON chat_attachment, chat_share_log TO finsight_app")


def downgrade() -> None:
    op.drop_table('chat_share_log')
    op.drop_table('chat_attachment')
    op.drop_column('chat_message', 'answer')
    op.drop_column('chat_session', 'pending_scopes')
    op.drop_column('chat_session', 'records_consent')
    op.drop_column('chat_session', 'mode')
