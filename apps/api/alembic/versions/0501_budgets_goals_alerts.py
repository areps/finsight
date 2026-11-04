"""Phase 5b: budgets, savings goals, alert state (planning records only — never posted). Additive.

Revision ID: 0501
Revises: 0401
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = '0501'
down_revision = '0401'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'budget',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('category_code', sa.String(16), nullable=False),
        sa.Column('period_kind', sa.String(16), nullable=False),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('category_code', 'period_kind', name='uq_budget_category_period'),
        sa.CheckConstraint("period_kind in ('calendar','salary_cycle')", name='ck_budget_period'),
        sa.CheckConstraint('amount > 0', name='ck_budget_amount'),
    )
    op.create_table(
        'savings_goal',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('target_amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('target_date', sa.Date()),
        sa.Column('fund_id', sa.Uuid(), sa.ForeignKey('fund.id')),
        sa.Column('account_id', sa.Uuid(), sa.ForeignKey('financial_account.id')),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('(fund_id is null) <> (account_id is null)', name='ck_goal_one_link'),
    )
    op.create_table(
        'alert_state',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('key', sa.Text(), nullable=False, unique=True),
        sa.Column('type', sa.String(24), nullable=False),
        sa.Column('fingerprint', sa.Text(), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('severity', sa.String(8), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('link', sa.Text()),
        sa.Column('data', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.Column('first_seen', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('last_changed', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True)),
        sa.Column('seen', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON budget, savings_goal, alert_state TO finsight_app")


def downgrade() -> None:
    op.drop_table('alert_state')
    op.drop_table('savings_goal')
    op.drop_table('budget')
