"""Phase 5b refinement: a savings goal's share of a shared account / set-aside pot (no double counting). Additive.

Revision ID: 0502
Revises: 0501
"""
from alembic import op
import sqlalchemy as sa


revision = '0502'
down_revision = '0501'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('savings_goal', sa.Column('allocated_amount', sa.Numeric(18, 2), nullable=True))
    op.create_check_constraint('ck_goal_allocation', 'savings_goal', 'allocated_amount is null or allocated_amount > 0')


def downgrade() -> None:
    op.drop_constraint('ck_goal_allocation', 'savings_goal', type_='check')
    op.drop_column('savings_goal', 'allocated_amount')
