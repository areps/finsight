"""A payment can have both a user-chosen and an automatic allocation to the same statement.

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("card_payment_allocation_card_cycle_id_posting_id_key", "card_payment_allocation")
    op.create_unique_constraint("uq_card_alloc_cycle_posting_method", "card_payment_allocation",
                                ["card_cycle_id", "posting_id", "method"])


def downgrade() -> None:
    op.drop_constraint("uq_card_alloc_cycle_posting_method", "card_payment_allocation")
    op.create_unique_constraint("card_payment_allocation_card_cycle_id_posting_id_key", "card_payment_allocation",
                                ["card_cycle_id", "posting_id"])
