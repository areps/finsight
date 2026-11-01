"""Owner validation of extraction (G2 condition 2) and per-card attribution on multi-card statements
(G2 condition 3). Additive.

Revision ID: 0010
Revises: 0009
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("statement_line", sa.Column("card", sa.String(length=40), nullable=True))
    op.add_column("statement_line", sa.Column("owner_check", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("statement", sa.Column("extracted_header", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("statement", sa.Column("owner_header_check", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("statement", sa.Column("owner_verified_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("statement", "owner_verified_at")
    op.drop_column("statement", "owner_header_check")
    op.drop_column("statement", "extracted_header")
    op.drop_column("statement_line", "owner_check")
    op.drop_column("statement_line", "card")
