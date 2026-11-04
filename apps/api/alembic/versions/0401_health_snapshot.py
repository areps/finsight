"""Phase 5a: monthly health-metric snapshots (FR-HEALTH-02). Additive.

Revision ID: 0401
Revises: 0301
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '0401'
down_revision = '0301'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'health_snapshot',
        sa.Column('month', sa.Date(), primary_key=True),
        sa.Column('metrics', postgresql.JSONB(), nullable=False),
        sa.Column('data_complete', sa.Boolean(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON health_snapshot TO finsight_app")


def downgrade() -> None:
    op.drop_table('health_snapshot')
